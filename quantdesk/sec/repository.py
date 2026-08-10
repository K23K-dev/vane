from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import PurePosixPath
from typing import Any, Iterable
from zoneinfo import ZoneInfo

from quantdesk.errors import FilingParseError, UpstreamDataError
from quantdesk.sec.client import SecClient
from quantdesk.sec.parser import ParsedForm4, ParsedTransaction, parse_form4_xml

SUBMISSIONS_ROOT = "https://data.sec.gov/submissions"
ARCHIVES_ROOT = "https://www.sec.gov/Archives/edgar/data"


@dataclass(frozen=True, slots=True)
class FilingReference:
    accession_number: str
    filing_date: date
    accepted_at: datetime | None
    report_date: date | None
    form: str
    primary_document: str


@dataclass(frozen=True, slots=True)
class RawInsiderEvent:
    id: str
    accession_number: str
    filing_url: str
    form: str
    code: str
    transaction_date: date
    filing_date: date
    accepted_at: datetime | None
    insider_name: str
    role: str
    security_title: str
    shares: Decimal | None
    price: Decimal | None
    value: Decimal | None
    post_transaction_shares: Decimal | None
    ownership: str | None
    nature_of_ownership: str | None
    derivative: bool
    period_of_report: date | None
    owner_key: tuple[str, ...]
    correction_slot: tuple[Any, ...]
    row_index: int = 0
    original_submission_date: date | None = None


@dataclass(frozen=True, slots=True)
class FilingEventsResult:
    events: tuple[RawInsiderEvent, ...]
    warnings: tuple[str, ...]
    filings_considered: int
    event_count_exact: bool = True


@dataclass(slots=True)
class _FilingFamily:
    period_of_report: date
    owner_key: tuple[str, ...]
    current_events: list[RawInsiderEvent]
    last_event_key: tuple[Any, ...]
    attributable: bool = True


class InsiderRepository:
    def __init__(
        self,
        client: SecClient,
        *,
        submissions_cache_seconds: int = 21_600,
        max_filings: int = 750,
        fetch_workers: int = 6,
    ) -> None:
        self.client = client
        self.submissions_cache_seconds = submissions_cache_seconds
        self.max_filings = max_filings
        self.fetch_workers = max(1, min(fetch_workers, 8))

    def events_for_cik(
        self,
        cik: str,
        *,
        start_date: date | None,
        event_limit: int | None = None,
    ) -> FilingEventsResult:
        """Return recent P/S events, scanning newest filings first when limited.

        ``event_limit`` is a stopping target rather than a filing count. The
        repository reads complete filings until it has proved that more than the
        requested number of deduplicated events exist, or until eligible history is
        exhausted. Results can therefore contain a few extra rows from the final
        atomic batch; the caller owns the final presentation slice.
        """

        if event_limit is not None and event_limit < 1:
            raise ValueError("event_limit must be positive")

        warnings: list[str] = []
        references = self._filing_references(
            cik, start_date=start_date, warnings=warnings
        )
        references_limited = False
        if len(references) > self.max_filings:
            references = references[-self.max_filings :]
            references_limited = True
            warnings.append(
                "SEC history was limited to the most recent "
                f"{self.max_filings} Form 4 filings."
            )

        (
            parsed_filings,
            candidates,
            failure_messages,
            circuit_reason,
            filings_considered,
            scan_complete,
        ) = self._collect_references(cik, references, event_limit=event_limit)
        failed = len(failure_messages)
        if circuit_reason:
            raise UpstreamDataError(
                "SEC ownership downloads stopped after repeated systemic failures. "
                f"{circuit_reason}"
            )
        if filings_considered and failed == filings_considered:
            reason = failure_messages[0] if failure_messages else "Unknown SEC error"
            raise UpstreamDataError(
                f"Every requested SEC ownership filing failed. {reason}"
            )
        if failed:
            warnings.append(
                f"Could not read {failed} of {filings_considered} "
                "SEC ownership filing(s)."
            )
            fair_access_failure = next(
                (
                    message
                    for message in failure_messages
                    if "SEC_USER_AGENT" in message or "HTTP 403" in message
                ),
                None,
            )
            if fair_access_failure:
                warnings.append(fair_access_failure)

        parsed_filings.sort(key=self._filing_sort_key)
        for parsed in parsed_filings:
            warnings.extend(parsed.warnings)
        events, replaced_count, amendment_warnings = self._deduplicate(candidates)
        warnings.extend(amendment_warnings)
        if replaced_count:
            warnings.append(
                f"Applied {replaced_count} Form 4/A correction(s) to matching "
                "transaction rows."
            )
        return FilingEventsResult(
            events=tuple(events),
            warnings=tuple(dict.fromkeys(warnings)),
            filings_considered=filings_considered,
            event_count_exact=scan_complete and not references_limited,
        )

    def _collect_references(
        self,
        cik: str,
        references: list[FilingReference],
        *,
        event_limit: int | None,
    ) -> tuple[
        list[ParsedForm4],
        list[RawInsiderEvent],
        list[str],
        str | None,
        int,
        bool,
    ]:
        if event_limit is None or not references:
            parsed, failures, circuit_reason = self._fetch_references(cik, references)
            candidates = [
                event for filing in parsed for event in self._to_events(filing)
            ]
            return (
                parsed,
                candidates,
                failures,
                circuit_reason,
                len(references),
                True,
            )

        minimum_batch_size = max(8, self.fetch_workers * 2)
        batch_size = minimum_batch_size
        next_index = len(references)
        processed_accessions: set[str] = set()
        contiguous_accessions: set[str] = set()
        parsed_by_accession: dict[str, ParsedForm4] = {}
        events_by_accession: dict[str, list[RawInsiderEvent]] = {}
        failures: list[str] = []
        circuit_reason: str | None = None
        force_complete_scan = False

        def fetch(selected: list[FilingReference], *, contiguous: bool) -> None:
            nonlocal circuit_reason
            if contiguous:
                contiguous_accessions.update(
                    reference.accession_number for reference in selected
                )
            pending = [
                reference
                for reference in selected
                if reference.accession_number not in processed_accessions
            ]
            if not pending or circuit_reason:
                return
            processed_accessions.update(
                reference.accession_number for reference in pending
            )
            parsed, batch_failures, batch_circuit = self._fetch_references(cik, pending)
            parsed_by_accession.update(
                (filing.accession_number, filing) for filing in parsed
            )
            events_by_accession.update(
                (filing.accession_number, self._to_events(filing))
                for filing in parsed
            )
            failures.extend(batch_failures)
            circuit_reason = batch_circuit

        while next_index > 0 and not circuit_reason:
            batch_start = max(0, next_index - batch_size)
            boundary_date = references[batch_start].filing_date
            while (
                batch_start > 0
                and references[batch_start - 1].filing_date == boundary_date
            ):
                batch_start -= 1
            fetch(references[batch_start:next_index], contiguous=True)
            next_index = batch_start

            closure_changed = True
            checked_amendments: set[str] = set()
            while closure_changed and not circuit_reason:
                closure_changed = False
                amendment_periods: set[date] = set()
                for filing in tuple(parsed_by_accession.values()):
                    if (
                        filing.accession_number in checked_amendments
                        or not filing.is_amendment
                        or not events_by_accession.get(filing.accession_number)
                    ):
                        continue
                    checked_amendments.add(filing.accession_number)
                    if filing.period_of_report is None:
                        force_complete_scan = True
                        continue
                    amendment_periods.add(filing.period_of_report)

                if force_complete_scan:
                    break
                if amendment_periods and any(
                    reference.accession_number not in processed_accessions
                    and reference.report_date is None
                    for reference in references
                ):
                    # A missing submissions report date can hide the original family
                    # for a parsed amendment. Exhaust the eligible window rather than
                    # silently reconciling against incomplete context.
                    force_complete_scan = True
                    break
                closure = [
                    reference
                    for reference in references
                    if reference.accession_number not in processed_accessions
                    and reference.report_date in amendment_periods
                ]
                if closure:
                    before = len(processed_accessions)
                    fetch(closure, contiguous=False)
                    closure_changed = len(processed_accessions) > before

            if force_complete_scan:
                batch_size = 128
                continue

            candidates = [
                event
                for filing_events in events_by_accession.values()
                for event in filing_events
            ]
            contiguous_candidates = [
                event
                for event in candidates
                if event.accession_number in contiguous_accessions
            ]
            if len(contiguous_candidates) > event_limit:
                events, _, _ = self._deduplicate(candidates)
                contiguous_event_count = sum(
                    event.accession_number in contiguous_accessions for event in events
                )
            else:
                # Deduplication cannot increase the number of events. Avoid repeating
                # the full amendment pass while a sparse scan is still below target.
                contiguous_event_count = len(contiguous_candidates)
            if contiguous_event_count > event_limit:
                break

            events_needed = event_limit + 1 - contiguous_event_count
            if contiguous_event_count:
                estimated_filings = (
                    events_needed * len(contiguous_accessions)
                    + contiguous_event_count
                    - 1
                ) // contiguous_event_count
                batch_size = min(
                    128,
                    max(minimum_batch_size, estimated_filings),
                )
            else:
                batch_size = min(128, batch_size * 2)

        parsed_filings = list(parsed_by_accession.values())
        candidates = [
            event
            for filing_events in events_by_accession.values()
            for event in filing_events
        ]
        scan_complete = next_index == 0
        return (
            parsed_filings,
            candidates,
            failures,
            circuit_reason,
            len(processed_accessions),
            scan_complete,
        )

    def _fetch_references(
        self, cik: str, references: list[FilingReference]
    ) -> tuple[list[ParsedForm4], list[str], str | None]:
        parsed: list[ParsedForm4] = []
        failures: list[str] = []
        systemic_failures: list[str] = []
        if not references:
            return parsed, failures, None

        reference_iterator = iter(references)
        pending: dict[Future[ParsedForm4], FilingReference] = {}
        executor = ThreadPoolExecutor(max_workers=self.fetch_workers)

        def fill_pending() -> None:
            while len(pending) < self.fetch_workers:
                try:
                    reference = next(reference_iterator)
                except StopIteration:
                    break
                future = executor.submit(self._fetch_filing, cik, reference)
                pending[future] = reference

        circuit_reason: str | None = None
        try:
            fill_pending()
            while pending:
                completed, _ = wait(tuple(pending), return_when=FIRST_COMPLETED)
                for future in completed:
                    pending.pop(future, None)
                    try:
                        parsed.append(future.result())
                    except (UpstreamDataError, FilingParseError, ValueError) as exc:
                        message = str(exc)
                        failures.append(message)
                        if self._is_systemic_sec_failure(exc):
                            systemic_failures.append(message)
                            if len(systemic_failures) >= 2:
                                circuit_reason = message
                                break
                if circuit_reason:
                    for future in pending:
                        future.cancel()
                    break
                fill_pending()
        finally:
            executor.shutdown(wait=True, cancel_futures=True)
        return parsed, failures, circuit_reason

    @staticmethod
    def _is_systemic_sec_failure(error: Exception) -> bool:
        indicators = (
            "HTTP 403",
            "HTTP 429",
            "SEC RETURNED 429",
            "SEC_USER_AGENT",
            "FAIR-ACCESS",
            "UNDECLARED AUTOMATED",
            "TRY AGAIN LATER",
        )
        seen: set[int] = set()
        current: BaseException | None = error
        while current is not None and id(current) not in seen:
            seen.add(id(current))
            message = str(current).upper()
            if any(indicator in message for indicator in indicators):
                return True
            current = current.__cause__ or current.__context__
        return False

    def _filing_references(
        self,
        cik: str,
        *,
        start_date: date | None,
        warnings: list[str] | None = None,
    ) -> list[FilingReference]:
        padded_cik = str(int(cik)).zfill(10)
        url = f"{SUBMISSIONS_ROOT}/CIK{padded_cik}.json"
        payload = self.client.get_json(
            url,
            namespace="sec-submissions",
            max_age_seconds=self.submissions_cache_seconds,
        )
        if not isinstance(payload, dict):
            raise UpstreamDataError("SEC submissions response was not an object")

        filings = payload.get("filings")
        if not isinstance(filings, dict):
            raise UpstreamDataError("SEC submissions response had no filings section")
        recent = filings.get("recent")
        if not isinstance(recent, dict) or not isinstance(
            recent.get("accessionNumber"), list
        ):
            raise UpstreamDataError(
                "SEC submissions response had an unexpected recent-filings schema"
            )
        references = self._references_from_columns(recent, start_date)

        older_files = filings.get("files")
        if isinstance(older_files, list):
            for descriptor in older_files:
                if not isinstance(descriptor, dict):
                    continue
                name = descriptor.get("name")
                if not isinstance(name, str) or not name.endswith(".json"):
                    continue
                filing_to = self._parse_date(descriptor.get("filingTo"))
                if (
                    start_date is not None
                    and filing_to is not None
                    and filing_to < start_date
                ):
                    continue
                try:
                    older = self.client.get_json(
                        f"{SUBMISSIONS_ROOT}/{name}",
                        namespace="sec-submissions",
                        max_age_seconds=self.submissions_cache_seconds,
                    )
                except UpstreamDataError as exc:
                    if warnings is not None:
                        warnings.append(
                            f"Older SEC submissions page {name} was unavailable; "
                            f"recent filings were retained. {exc}"
                        )
                    if self._is_systemic_sec_failure(exc):
                        break
                    continue
                if not isinstance(older, dict) or not isinstance(
                    older.get("accessionNumber"), list
                ):
                    if warnings is not None:
                        warnings.append(
                            f"Older SEC submissions page {name} had an unexpected "
                            "schema; recent filings were retained."
                        )
                    continue
                references.extend(self._references_from_columns(older, start_date))

        unique = {reference.accession_number: reference for reference in references}
        return sorted(unique.values(), key=self._reference_sort_key)

    @classmethod
    def _references_from_columns(
        cls, columns: Any, start_date: date | None
    ) -> list[FilingReference]:
        if not isinstance(columns, dict):
            return []
        accession_numbers = columns.get("accessionNumber")
        if not isinstance(accession_numbers, list):
            return []
        references: list[FilingReference] = []
        for index, raw_accession in enumerate(accession_numbers):
            form = str(cls._column_value(columns, "form", index) or "").upper()
            if form not in {"4", "4/A"}:
                continue
            filing_date = cls._parse_date(
                cls._column_value(columns, "filingDate", index)
            )
            if filing_date is None or (
                start_date is not None and filing_date < start_date
            ):
                continue
            accession = str(raw_accession or "").strip()
            if not accession:
                continue
            references.append(
                FilingReference(
                    accession_number=accession,
                    filing_date=filing_date,
                    accepted_at=cls._parse_datetime(
                        cls._column_value(columns, "acceptanceDateTime", index)
                    ),
                    report_date=cls._parse_date(
                        cls._column_value(columns, "reportDate", index)
                    ),
                    form=form,
                    primary_document=str(
                        cls._column_value(columns, "primaryDocument", index) or ""
                    ).strip(),
                )
            )
        return references

    def _fetch_filing(self, cik: str, reference: FilingReference) -> ParsedForm4:
        unpadded_cik = str(int(cik))
        accession_compact = reference.accession_number.replace("-", "")
        filing_base = f"{ARCHIVES_ROOT}/{unpadded_cik}/{accession_compact}"
        filing_url = f"{filing_base}/{reference.accession_number}-index.html"

        # The submissions API can report a display/XSL path such as
        # xslF345X06/form4.xml. That path renders HTML; the raw XML is stored at
        # the same accession's root under the basename. Keep the reported path on
        # FilingReference, but fetch the untransformed document for parsing.
        raw_name = PurePosixPath(reference.primary_document).name
        candidate_urls: list[str] = []
        if raw_name:
            candidate_urls.append(f"{filing_base}/{raw_name}")
        primary_path = PurePosixPath(reference.primary_document)
        if reference.primary_document and ".." not in primary_path.parts:
            candidate_urls.append(f"{filing_base}/{reference.primary_document}")

        parse_errors: list[Exception] = []
        for document_url in dict.fromkeys(candidate_urls):
            try:
                payload = self.client.get_bytes(
                    document_url,
                    namespace="sec-form4",
                    max_age_seconds=604_800,
                )
                return parse_form4_xml(
                    payload,
                    accession_number=reference.accession_number,
                    filing_url=filing_url,
                    form=reference.form,
                    filing_date=reference.filing_date,
                    accepted_at=reference.accepted_at,
                )
            except UpstreamDataError as exc:
                if self._is_systemic_sec_failure(exc):
                    raise
                parse_errors.append(exc)
            except FilingParseError as exc:
                parse_errors.append(exc)

        for document_url in self._xml_urls_from_index(filing_base):
            if document_url in candidate_urls:
                continue
            try:
                payload = self.client.get_bytes(
                    document_url,
                    namespace="sec-form4",
                    max_age_seconds=604_800,
                )
                return parse_form4_xml(
                    payload,
                    accession_number=reference.accession_number,
                    filing_url=filing_url,
                    form=reference.form,
                    filing_date=reference.filing_date,
                    accepted_at=reference.accepted_at,
                )
            except UpstreamDataError as exc:
                if self._is_systemic_sec_failure(exc):
                    raise
                parse_errors.append(exc)
            except FilingParseError as exc:
                parse_errors.append(exc)

        if parse_errors and all(
            isinstance(error, UpstreamDataError) for error in parse_errors
        ):
            raise UpstreamDataError(str(parse_errors[-1])) from parse_errors[-1]
        raise FilingParseError(
            f"No ownership XML could be parsed for {reference.accession_number}"
        ) from (parse_errors[-1] if parse_errors else None)

    def _xml_urls_from_index(self, filing_base: str) -> Iterable[str]:
        payload = self.client.get_json(
            f"{filing_base}/index.json",
            namespace="sec-filing-index",
            max_age_seconds=604_800,
        )
        directory = payload.get("directory") if isinstance(payload, dict) else None
        items = directory.get("item") if isinstance(directory, dict) else None
        if not isinstance(items, list):
            return ()
        names = [
            str(item.get("name"))
            for item in items
            if isinstance(item, dict)
            and str(item.get("name", "")).lower().endswith(".xml")
        ]
        return tuple(f"{filing_base}/{name}" for name in names[:12])

    @classmethod
    def _to_events(cls, filing: ParsedForm4) -> list[RawInsiderEvent]:
        if filing.filing_date is None:
            return []
        owners = filing.owners
        owner_key = tuple(
            sorted(
                (owner.cik or owner.name).strip().upper()
                for owner in owners
                if owner.cik or owner.name
            )
        )
        insider_name = "; ".join(dict.fromkeys(owner.name for owner in owners))
        role = "; ".join(dict.fromkeys(owner.role for owner in owners))
        insider_name = insider_name or "Unknown insider"
        role = role or "Role not reported"
        slot_counts: Counter[tuple[Any, ...]] = Counter()
        events: list[RawInsiderEvent] = []
        for transaction in filing.transactions:
            slot_base = cls._slot_base(filing, transaction, owner_key)
            occurrence = slot_counts[slot_base]
            slot_counts[slot_base] += 1
            correction_slot = (*slot_base, occurrence)
            event_id = hashlib.sha256(
                json.dumps(
                    [filing.accession_number, transaction.row_index, correction_slot],
                    default=str,
                    separators=(",", ":"),
                ).encode("utf-8")
            ).hexdigest()[:24]
            events.append(
                RawInsiderEvent(
                    id=event_id,
                    accession_number=filing.accession_number,
                    filing_url=filing.filing_url,
                    form=filing.document_type,
                    code=transaction.code,
                    transaction_date=transaction.transaction_date,
                    filing_date=filing.filing_date,
                    accepted_at=filing.accepted_at,
                    insider_name=insider_name,
                    role=role,
                    security_title=transaction.security_title,
                    shares=transaction.shares,
                    price=transaction.price,
                    value=transaction.value,
                    post_transaction_shares=transaction.post_transaction_shares,
                    ownership=transaction.ownership,
                    nature_of_ownership=transaction.nature_of_ownership,
                    derivative=transaction.derivative,
                    period_of_report=filing.period_of_report,
                    owner_key=owner_key,
                    correction_slot=correction_slot,
                    row_index=transaction.row_index,
                    original_submission_date=(
                        filing.original_submission_date
                        if filing.is_amendment
                        else None
                    ),
                )
            )
        return events

    @staticmethod
    def _slot_base(
        filing: ParsedForm4,
        transaction: ParsedTransaction,
        owner_key: tuple[str, ...],
    ) -> tuple[Any, ...]:
        return (
            filing.period_of_report,
            owner_key,
            transaction.transaction_date,
            transaction.code,
            transaction.derivative,
            " ".join(transaction.security_title.upper().split()),
            (transaction.ownership or "").upper(),
        )

    @classmethod
    def _deduplicate(
        cls, candidates: list[RawInsiderEvent]
    ) -> tuple[list[RawInsiderEvent], int, tuple[str, ...]]:
        """Apply only amendments that can be tied to one prior filing family.

        Form 4/A has no dependable original-accession pointer. Chronological filing
        families prevent a later independent Form 4 from being absorbed into an older
        amendment. Ambiguous amendments remain visible and produce a warning.
        """

        by_accession: dict[str, list[RawInsiderEvent]] = defaultdict(list)
        for event in candidates:
            by_accession[event.accession_number].append(event)
        filing_groups = list(by_accession.values())
        for group in filing_groups:
            group.sort(key=lambda event: (event.row_index, cls._event_sort_key(event)))
        filing_groups.sort(key=lambda group: cls._event_sort_key(group[0]))

        families: list[_FilingFamily] = []
        replaced_count = 0
        warnings: list[str] = []
        for filing_events in filing_groups:
            first = filing_events[0]
            is_amendment = first.form.upper().endswith("/A")
            has_identity = first.period_of_report is not None and bool(first.owner_key)
            if not is_amendment:
                families.append(
                    _FilingFamily(
                        period_of_report=first.period_of_report or date.min,
                        owner_key=first.owner_key,
                        current_events=list(filing_events),
                        last_event_key=cls._event_sort_key(filing_events[-1]),
                        attributable=has_identity,
                    )
                )
                continue

            eligible = (
                [
                    family
                    for family in families
                    if family.attributable
                    and has_identity
                    and family.period_of_report == first.period_of_report
                    and family.owner_key == first.owner_key
                ]
                if has_identity
                else []
            )
            target = cls._select_amendment_family(eligible)
            if target is None:
                qualifier = "ambiguous" if eligible else "unattributable"
                warnings.append(
                    f"Form 4/A {first.accession_number} was {qualifier}; its rows "
                    "were kept without replacing a prior filing."
                )
                families.append(
                    _FilingFamily(
                        period_of_report=first.period_of_report or date.min,
                        owner_key=first.owner_key,
                        current_events=list(filing_events),
                        last_event_key=cls._event_sort_key(filing_events[-1]),
                        attributable=False,
                    )
                )
                continue

            replaced, row_warnings = cls._apply_amendment(target, filing_events)
            replaced_count += replaced
            warnings.extend(row_warnings)
            target.last_event_key = cls._event_sort_key(filing_events[-1])

        chosen = [event for family in families for event in family.current_events]
        chosen.sort(key=cls._event_sort_key)
        return chosen, replaced_count, tuple(dict.fromkeys(warnings))

    @staticmethod
    def _select_amendment_family(
        candidates: list[_FilingFamily],
    ) -> _FilingFamily | None:
        # Corrected amendment contents can resemble a different independent filing;
        # they therefore cannot prove which prior family was amended.
        if len(candidates) == 1:
            return candidates[0]
        return None

    @classmethod
    def _apply_amendment(
        cls,
        family: _FilingFamily,
        amendment_events: list[RawInsiderEvent],
    ) -> tuple[int, list[str]]:
        available = list(family.current_events)
        replacements: list[tuple[RawInsiderEvent, RawInsiderEvent]] = []
        unmatched: list[RawInsiderEvent] = []
        ambiguous_rows = 0

        for amended in amendment_events:
            structural = [
                event
                for event in available
                if cls._structural_row_key(event) == cls._structural_row_key(amended)
            ]
            if len(structural) > 1:
                exact = [
                    event
                    for event in structural
                    if cls._exact_row_key(event) == cls._exact_row_key(amended)
                ]
                structural = exact if len(exact) == 1 else structural

            match: RawInsiderEvent | None = None
            if len(structural) == 1:
                match = structural[0]
            elif not structural:
                same_row = [
                    event for event in available if event.row_index == amended.row_index
                ]
                if len(same_row) == 1 and (
                    len(amendment_events) == len(family.current_events)
                    or len(family.current_events) == 1
                ):
                    match = same_row[0]
            if match is None:
                unmatched.append(amended)
                if structural:
                    ambiguous_rows += 1
                continue
            available.remove(match)
            replacements.append((match, amended))

        replaced_ids = {original.id for original, _ in replacements}
        family.current_events = [
            event for event in family.current_events if event.id not in replaced_ids
        ]
        family.current_events.extend(amended for _, amended in replacements)
        family.current_events.extend(unmatched)

        warnings: list[str] = []
        if unmatched:
            reason = "ambiguous" if ambiguous_rows else "not safely matched"
            warnings.append(
                f"Form 4/A {amendment_events[0].accession_number} had "
                f"{len(unmatched)} row(s) {reason}; both versions were kept."
            )
        return len(replacements), warnings

    @staticmethod
    def _structural_row_key(event: RawInsiderEvent) -> tuple[Any, ...]:
        return (
            event.transaction_date,
            event.derivative,
            " ".join(event.security_title.upper().split()),
            (event.ownership or "").upper(),
        )

    @classmethod
    def _exact_row_key(cls, event: RawInsiderEvent) -> tuple[Any, ...]:
        return (
            *cls._structural_row_key(event),
            event.code,
            event.shares,
            event.price,
            event.post_transaction_shares,
        )

    @staticmethod
    def _column_value(columns: dict[str, Any], name: str, index: int) -> Any:
        values = columns.get(name)
        return (
            values[index] if isinstance(values, list) and index < len(values) else None
        )

    @staticmethod
    def _parse_date(value: Any) -> date | None:
        if not value:
            return None
        try:
            return date.fromisoformat(str(value)[:10])
        except ValueError:
            return None

    @staticmethod
    def _parse_datetime(value: Any) -> datetime | None:
        if not value:
            return None
        text = str(value).strip().replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=ZoneInfo("America/New_York"))
        return parsed.astimezone(timezone.utc)

    @staticmethod
    def _reference_sort_key(reference: FilingReference) -> tuple[Any, ...]:
        accepted = reference.accepted_at or datetime.combine(
            reference.filing_date, datetime.min.time(), tzinfo=timezone.utc
        )
        return accepted, reference.accession_number

    @staticmethod
    def _filing_sort_key(filing: ParsedForm4) -> tuple[Any, ...]:
        fallback_date = filing.filing_date or date.min
        accepted = filing.accepted_at or datetime.combine(
            fallback_date, datetime.min.time(), tzinfo=timezone.utc
        )
        return accepted, filing.accession_number

    @staticmethod
    def _event_sort_key(event: RawInsiderEvent) -> tuple[Any, ...]:
        accepted = event.accepted_at or datetime.combine(
            event.filing_date, datetime.min.time(), tzinfo=timezone.utc
        )
        return accepted, event.accession_number, event.id
