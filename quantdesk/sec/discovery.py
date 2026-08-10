from __future__ import annotations

import hashlib
import html
import re
from collections import defaultdict
from collections.abc import Callable, Iterable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from itertools import pairwise
from typing import Literal
from urllib.parse import urlencode
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

from quantdesk.errors import FilingParseError, UpstreamDataError
from quantdesk.models import DiscoverItem, DiscoverResponse, SecurityMatch
from quantdesk.sec.client import SecClient
from quantdesk.sec.directory import SecurityDirectory
from quantdesk.sec.parser import ParsedForm4, parse_form4_xml
from quantdesk.sec.repository import InsiderRepository, RawInsiderEvent

DiscoverSide = Literal["both", "purchase", "sale"]
DiscoverStopReason = Literal[
    "feed_exhausted",
    "limit_satisfied",
    "safety_limit",
    "feed_failure",
    "malformed_feed",
    "official_date_changed",
    "order_regression",
    "filing_failure",
    "systemic_filing_failure",
    "unresolved_amendment",
]

CURRENT_FILINGS_ROOT = "https://www.sec.gov/cgi-bin/browse-edgar"
FILING_CACHE_SECONDS = 604_800
EASTERN = ZoneInfo("America/New_York")

_ACCESSION_PATTERN = re.compile(r"\b(\d{10}-\d{2}-\d{6})\b")
_ARCHIVE_LINK_PATTERN = re.compile(
    r"/Archives/edgar/data/(?P<cik>\d+)/(?P<compact>\d{18})/",
    re.IGNORECASE,
)
_OWNERSHIP_XML_PATTERN = re.compile(
    rb"<ownershipDocument\b.*?</ownershipDocument\s*>",
    re.IGNORECASE | re.DOTALL,
)
_FILED_PATTERN = re.compile(r"\bFiled:\s*(\d{4}-\d{2}-\d{2})\b", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class _FeedEntry:
    accession_number: str
    form: str
    filing_date: date
    accepted_at: datetime
    filing_url: str
    submission_url: str


class DiscoveryFeed:
    """Load a bounded, issuer-attributed latest Form 4 tape.

    The small interface hides Atom pagination, repeated owner/issuer entries,
    complete-submission extraction, amendment handling, conservative ticker
    attribution, and response aggregation. ``scope_complete`` is true only when
    the current official filing date was exhausted without filing failures.
    """

    def __init__(
        self,
        client: SecClient,
        directory: SecurityDirectory,
        *,
        page_size: int = 100,
        max_pages: int = 4,
        max_filings: int = 100,
        fetch_workers: int = 6,
    ) -> None:
        self.client = client
        self.directory = directory
        self.page_size = max(1, min(page_size, 100))
        self.max_pages = max(1, max_pages)
        self.max_filings = max(1, max_filings)
        self.fetch_workers = max(1, min(fetch_workers, 8))

    def discover(
        self, *, side: DiscoverSide = "both", limit: int = 20
    ) -> DiscoverResponse:
        if side not in {"both", "purchase", "sale"}:
            raise ValueError(f"Unsupported Discover side: {side}")
        if limit < 1:
            raise ValueError("limit must be positive")

        warnings: list[str] = []
        entries_by_accession: dict[str, _FeedEntry] = {}
        parsed_by_accession: dict[str, ParsedForm4] = {}
        feed_pages_loaded = 0
        entries_seen = 0
        filings_considered = 0
        filing_failures: list[str] = []
        incomplete_filings = 0
        official_filing_date: date | None = None
        as_of_accepted_at: datetime | None = None
        previous_page_oldest: datetime | None = None
        stop_reason: DiscoverStopReason | None = None

        for page_index in range(self.max_pages):
            start = page_index * self.page_size
            try:
                payload = self.client.get_bytes_uncached(self._feed_url(start))
                page_entries, raw_count, page_warnings = self._parse_feed(payload)
            except UpstreamDataError as exc:
                if feed_pages_loaded == 0:
                    raise
                warnings.append(
                    f"The SEC current-filings page at offset {start} was unavailable; "
                    "newer loaded filings were retained."
                )
                warnings.append(str(exc))
                stop_reason = "feed_failure"
                break

            feed_pages_loaded += 1
            entries_seen += raw_count
            warnings.extend(page_warnings)
            if not page_entries:
                if raw_count:
                    if not entries_by_accession:
                        raise UpstreamDataError(
                            "The first SEC current-filings page contained entries, "
                            "but none could be validated; retry the feed."
                        )
                    warnings.append(
                        "The SEC current-filings page contained entries, but none "
                        "could be validated; retry the feed before treating it as "
                        "exhausted."
                    )
                    stop_reason = "malformed_feed"
                else:
                    stop_reason = "feed_exhausted"
                break

            if official_filing_date is None:
                official_filing_date = page_entries[0].filing_date
                as_of_accepted_at = page_entries[0].accepted_at

            if any(entry.filing_date > official_filing_date for entry in page_entries):
                warnings.append(
                    "The SEC current-filings official date advanced while paging; "
                    "newer loaded filings were retained, but the scan must be retried."
                )
                stop_reason = "official_date_changed"
                break

            seen_older_date = False
            date_order_regressed = False
            for entry in page_entries:
                if entry.filing_date < official_filing_date:
                    seen_older_date = True
                elif seen_older_date:
                    date_order_regressed = True
                    break

            if (
                any(
                    later.accepted_at > earlier.accepted_at
                    for earlier, later in pairwise(page_entries)
                )
                or (
                    previous_page_oldest is not None
                    and page_entries[0].accepted_at > previous_page_oldest
                )
                or date_order_regressed
            ):
                warnings.append(
                    "The SEC current-filings acceptance order changed while paging; "
                    "newer loaded filings were retained, but the scan must be retried."
                )
                stop_reason = "order_regression"
                break

            current_day_entries = [
                entry
                for entry in page_entries
                if entry.filing_date == official_filing_date
            ]
            previous_page_oldest = page_entries[-1].accepted_at
            malformed_page = len(page_entries) < raw_count

            new_entries: list[_FeedEntry] = []
            for entry in current_day_entries:
                if entry.accession_number in entries_by_accession:
                    continue
                entries_by_accession[entry.accession_number] = entry
                new_entries.append(entry)

            remaining = self.max_filings - filings_considered
            if len(new_entries) > remaining:
                new_entries = new_entries[:remaining]
                stop_reason = "safety_limit"
            if new_entries:
                loaded, failures, circuit_reason, incomplete = self._fetch_entries(
                    new_entries
                )
                filings_considered += len(new_entries)
                parsed_by_accession.update(
                    (filing.accession_number, filing) for filing in loaded
                )
                filing_failures.extend(failures)
                incomplete_filings += incomplete
                if circuit_reason:
                    warnings.append(
                        "SEC ownership downloads stopped after repeated systemic "
                        f"failures; completed filings were retained. {circuit_reason}"
                    )
                    stop_reason = "systemic_filing_failure"

            items, _, _ = self._reconciled_items(parsed_by_accession.values())
            matching_items = self._filter_and_sort(items, side)

            if stop_reason == "systemic_filing_failure":
                break
            if malformed_page:
                warnings.append(
                    "At least one entry on the SEC current-filings page was malformed; "
                    "the loaded results are partial and should be retried."
                )
                stop_reason = "malformed_feed"
                break
            if seen_older_date:
                stop_reason = "feed_exhausted"
                break
            short_page = raw_count < self.page_size
            if short_page:
                stop_reason = "feed_exhausted"
                break
            if stop_reason == "safety_limit" or filings_considered >= self.max_filings:
                stop_reason = "safety_limit"
                break
            if len(matching_items) >= limit:
                cutoff = matching_items[limit - 1].accepted_at
                oldest_page_acceptance = current_day_entries[-1].accepted_at
                if cutoff is None or oldest_page_acceptance < cutoff:
                    stop_reason = "limit_satisfied"
                    break

        else:
            stop_reason = "safety_limit"

        assert stop_reason is not None

        if entries_by_accession and not parsed_by_accession:
            reason = filing_failures[0] if filing_failures else "No filing was readable"
            raise UpstreamDataError(
                f"Every requested SEC ownership filing failed. {reason}"
            )

        items, reconcile_warnings, unresolved_amendments = self._reconciled_items(
            parsed_by_accession.values()
        )
        warnings.extend(reconcile_warnings)
        matching_items = self._filter_and_sort(items, side)
        failed_count = len(filing_failures) + incomplete_filings
        successful_stops = {"feed_exhausted", "limit_satisfied"}
        if failed_count and stop_reason in successful_stops:
            stop_reason = "filing_failure"
        elif unresolved_amendments and stop_reason in successful_stops:
            stop_reason = "unresolved_amendment"
        latest_prefix_complete = stop_reason in successful_stops
        scope_complete = stop_reason == "feed_exhausted" and latest_prefix_complete

        if failed_count:
            warnings.append(
                f"Could not complete {failed_count} of {filings_considered} "
                "unique SEC ownership filing(s); the feed is partial."
            )
        if stop_reason == "safety_limit":
            warnings.append(
                "Discover reached its bounded SEC scan limit; older filings from the "
                "current official filing date were not scanned."
            )
        elif stop_reason == "limit_satisfied":
            warnings.append(
                "Discover stopped after the requested latest results and their "
                "acceptance-time tie; older filings from the official date were not "
                "scanned."
            )
        if not matching_items:
            warnings.append(
                "No attributable Form 4 purchase or sale groups matched this view."
            )

        return DiscoverResponse(
            fetched_at=datetime.now(UTC),
            side=side,
            official_filing_date=official_filing_date,
            as_of_accepted_at=as_of_accepted_at,
            feed_pages_loaded=feed_pages_loaded,
            entries_seen=entries_seen,
            unique_filings_found=len(entries_by_accession),
            filings_considered=filings_considered,
            filings_loaded=len(parsed_by_accession),
            filings_failed=failed_count,
            scope_complete=scope_complete,
            latest_prefix_complete=latest_prefix_complete,
            stop_reason=stop_reason,
            items_truncated=(not scope_complete or len(matching_items) > limit),
            warnings=list(dict.fromkeys(warnings)),
            items=matching_items[:limit],
        )

    def _feed_url(self, start: int) -> str:
        parameters = {
            "action": "getcurrent",
            "type": "4",
            "owner": "only",
            "count": self.page_size,
            "start": start,
            "output": "atom",
        }
        return f"{CURRENT_FILINGS_ROOT}?{urlencode(parameters)}"

    @classmethod
    def _parse_feed(cls, payload: bytes) -> tuple[list[_FeedEntry], int, list[str]]:
        try:
            root = ElementTree.fromstring(payload)
        except (ElementTree.ParseError, ValueError, TypeError) as exc:
            raise UpstreamDataError(
                "SEC current-filings Atom response was not valid XML"
            ) from exc

        raw_entries = list(root.findall("{*}entry"))
        parsed: list[_FeedEntry] = []
        ignored = 0
        for element in raw_entries:
            entry = cls._parse_feed_entry(element)
            if entry is None:
                ignored += 1
            else:
                parsed.append(entry)
        warnings = (
            [f"Ignored {ignored} malformed SEC current-filings feed entry(s)."]
            if ignored
            else []
        )
        return parsed, len(raw_entries), warnings

    @classmethod
    def _parse_feed_entry(cls, element: ElementTree.Element) -> _FeedEntry | None:
        identity = cls._element_text(element, "id")
        updated = cls._parse_datetime(cls._element_text(element, "updated"))
        category_terms = {
            str(category.get("term") or "").strip().upper()
            for category in element.findall("{*}category")
        }
        form = (
            "4/A" if "4/A" in category_terms else "4" if "4" in category_terms else ""
        )
        filing_url = ""
        for link in element.findall("{*}link"):
            href = str(link.get("href") or "").strip()
            if href and (link.get("rel") in {None, "alternate"}):
                filing_url = href
                break

        accession_match = _ACCESSION_PATTERN.search(f"{identity} {filing_url}")
        archive_match = _ARCHIVE_LINK_PATTERN.search(filing_url)
        if not accession_match or not archive_match or not updated or not form:
            return None
        accession = accession_match.group(1)
        if archive_match.group("compact") != accession.replace("-", ""):
            return None

        summary = element.find("{*}summary")
        summary_text = " ".join(summary.itertext()) if summary is not None else ""
        summary_text = html.unescape(re.sub(r"<[^>]+>", " ", summary_text))
        filed_match = _FILED_PATTERN.search(" ".join(summary_text.split()))
        try:
            filing_date = (
                date.fromisoformat(filed_match.group(1))
                if filed_match
                else updated.astimezone(EASTERN).date()
            )
        except ValueError:
            return None

        archive_cik = archive_match.group("cik")
        compact = archive_match.group("compact")
        submission_url = (
            "https://www.sec.gov/Archives/edgar/data/"
            f"{archive_cik}/{compact}/{accession}.txt"
        )
        return _FeedEntry(
            accession_number=accession,
            form=form,
            filing_date=filing_date,
            accepted_at=updated,
            filing_url=filing_url,
            submission_url=submission_url,
        )

    @staticmethod
    def _element_text(element: ElementTree.Element, name: str) -> str:
        child = element.find(f"{{*}}{name}")
        return (child.text or "").strip() if child is not None else ""

    @staticmethod
    def _parse_datetime(value: str) -> datetime | None:
        if not value:
            return None
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=EASTERN)
        return parsed.astimezone(UTC)

    def _fetch_entries(
        self, entries: list[_FeedEntry]
    ) -> tuple[list[ParsedForm4], list[str], str | None, int]:
        parsed: list[ParsedForm4] = []
        failures: list[str] = []
        systemic_failures: list[str] = []
        iterator = iter(entries)
        pending: dict[Future[ParsedForm4], _FeedEntry] = {}
        abandoned: dict[Future[ParsedForm4], _FeedEntry] = {}
        executor = ThreadPoolExecutor(max_workers=self.fetch_workers)

        def fill_pending() -> None:
            while len(pending) < self.fetch_workers:
                try:
                    entry = next(iterator)
                except StopIteration:
                    break
                pending[executor.submit(self._fetch_entry, entry)] = entry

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
                        if InsiderRepository._is_systemic_sec_failure(exc):
                            systemic_failures.append(message)
                            if len(systemic_failures) >= 2:
                                circuit_reason = message
                                break
                if circuit_reason:
                    for future, entry in pending.items():
                        if not future.cancel():
                            abandoned[future] = entry
                    pending.clear()
                    break
                fill_pending()
        finally:
            executor.shutdown(wait=True, cancel_futures=True)

        # Futures already running when the circuit opened may still complete during
        # shutdown. Retain those successes instead of discarding useful newer data.
        for future in abandoned:
            if future.cancelled():
                continue
            try:
                parsed.append(future.result())
            except (UpstreamDataError, FilingParseError, ValueError) as exc:
                failures.append(str(exc))

        incomplete = max(0, len(entries) - len(parsed) - len(failures))
        return parsed, failures, circuit_reason, incomplete

    def _fetch_entry(self, entry: _FeedEntry) -> ParsedForm4:
        payload = self.client.get_bytes(
            entry.submission_url,
            namespace="sec-form4-submission",
            max_age_seconds=FILING_CACHE_SECONDS,
        )
        ownership_xml = _OWNERSHIP_XML_PATTERN.search(payload)
        if ownership_xml is None:
            raise FilingParseError(
                f"Complete submission {entry.accession_number} had no ownership XML"
            )
        return parse_form4_xml(
            ownership_xml.group(0),
            accession_number=entry.accession_number,
            filing_url=entry.filing_url,
            form=entry.form,
            filing_date=entry.filing_date,
            accepted_at=entry.accepted_at,
        )

    def _reconciled_items(
        self, filings: Iterable[ParsedForm4]
    ) -> tuple[list[DiscoverItem], list[str], bool]:
        by_issuer: dict[str, list[ParsedForm4]] = defaultdict(list)
        missing_issuer = 0
        unresolved_amendments = 0
        warnings: list[str] = []
        for filing in filings:
            for warning in filing.warnings:
                warnings.append(f"Form 4 {filing.accession_number}: {warning}")
            if filing.is_amendment and not filing.transactions:
                unresolved_amendments += 1
                warnings.append(
                    f"Form 4/A {filing.accession_number} contained no parseable P/S "
                    "rows; whether it corrects an earlier P/S disclosure is unresolved."
                )
            issuer_cik = self._normalize_cik(filing.issuer_cik)
            if issuer_cik is None:
                missing_issuer += 1
                continue
            by_issuer[issuer_cik].append(filing)

        if missing_issuer:
            warnings.append(
                f"Omitted {missing_issuer} filing(s) without a valid XML issuer CIK."
            )
        items: list[DiscoverItem] = []
        unmapped = 0
        ambiguous = 0
        for issuer_cik, issuer_filings in by_issuer.items():
            matches = self.directory.tickers_for_cik(issuer_cik)
            if not matches:
                unmapped += len(issuer_filings)
                continue
            if len(matches) != 1:
                ambiguous += len(issuer_filings)
                continue
            security = matches[0]
            candidates = [
                event
                for filing in issuer_filings
                for event in InsiderRepository._to_events(filing)
            ]
            events, replaced_count, amendment_warnings = InsiderRepository._deduplicate(
                candidates
            )
            warnings.extend(amendment_warnings)
            if replaced_count:
                warnings.append(
                    f"Applied {replaced_count} Form 4/A correction(s) for "
                    f"{security.ticker}."
                )
            items.extend(self._aggregate_events(events, security))

        if unmapped:
            warnings.append(
                f"Omitted {unmapped} filing(s) whose XML issuer CIK had no unique "
                "current ticker mapping."
            )
        if ambiguous:
            warnings.append(
                f"Omitted {ambiguous} filing(s) because the XML issuer CIK maps to "
                "multiple current tickers."
            )
        return items, list(dict.fromkeys(warnings)), bool(unresolved_amendments)

    @classmethod
    def _aggregate_events(
        cls, events: list[RawInsiderEvent], security: SecurityMatch
    ) -> list[DiscoverItem]:
        groups: dict[tuple[str, str], list[RawInsiderEvent]] = defaultdict(list)
        for event in events:
            groups[(event.accession_number, event.code)].append(event)

        items: list[DiscoverItem] = []
        for (accession, code), group in groups.items():
            representative = group[0]
            security_kinds = {
                (
                    event.derivative,
                    " ".join(event.security_title.upper().split()),
                )
                for event in group
            }
            compatible_units = len(security_kinds) == 1
            combined_value = cls._complete_sum(group, lambda event: event.value)
            combined_shares = (
                cls._complete_sum(group, lambda event: event.shares)
                if compatible_units
                else None
            )
            weighted_notional = (
                cls._complete_sum(
                    group,
                    lambda event: (
                        event.shares * event.price
                        if event.shares is not None and event.price is not None
                        else None
                    ),
                )
                if compatible_units
                else None
            )
            weighted_price = (
                weighted_notional / combined_shares
                if combined_shares not in {None, Decimal(0)}
                and weighted_notional is not None
                else None
            )
            ownerships = {event.ownership for event in group if event.ownership}
            derivatives = {event.derivative for event in group}
            transaction_dates = [event.transaction_date for event in group]
            owner_keys = list(dict.fromkeys(representative.owner_key))
            group_id = hashlib.sha256(
                f"{security.cik}|{accession}|{code}".encode()
            ).hexdigest()[:24]
            items.append(
                DiscoverItem(
                    id=group_id,
                    ticker=security.ticker,
                    company_name=security.company_name,
                    cik=security.cik,
                    exchange=security.exchange,
                    accession_number=accession,
                    filing_url=representative.filing_url,
                    form=representative.form,
                    filing_date=representative.filing_date,
                    accepted_at=representative.accepted_at,
                    code=code,  # type: ignore[arg-type]
                    side="purchase" if code == "P" else "sale",
                    transaction_date_start=min(transaction_dates),
                    transaction_date_end=max(transaction_dates),
                    insider_name=representative.insider_name,
                    owner_keys=owner_keys,
                    role=representative.role,
                    security_titles=sorted({event.security_title for event in group}),
                    transaction_count=len(group),
                    combined_value=cls._decimal_float(combined_value),
                    combined_shares=cls._decimal_float(combined_shares),
                    weighted_price=cls._decimal_float(weighted_price),
                    ownership=(
                        next(iter(ownerships))
                        if len(ownerships) == 1
                        else "Mixed"
                        if ownerships
                        else None
                    ),
                    derivative=(
                        next(iter(derivatives)) if len(derivatives) == 1 else None
                    ),
                    cluster_size=len(owner_keys),
                )
            )
        return items

    @staticmethod
    def _complete_sum(
        events: list[RawInsiderEvent],
        select: Callable[[RawInsiderEvent], Decimal | None],
    ) -> Decimal | None:
        values = [select(event) for event in events]
        if any(value is None or not value.is_finite() for value in values):
            return None
        return sum((value for value in values if value is not None), Decimal(0))

    @staticmethod
    def _decimal_float(value: Decimal | None) -> float | None:
        return float(value) if value is not None and value.is_finite() else None

    @staticmethod
    def _normalize_cik(value: str | None) -> str | None:
        if not value:
            return None
        normalized = value.strip()
        return normalized.zfill(10) if normalized.isdigit() else None

    @staticmethod
    def _filter_and_sort(
        items: list[DiscoverItem], side: DiscoverSide
    ) -> list[DiscoverItem]:
        filtered = [item for item in items if side == "both" or item.side == side]
        minimum = datetime.min.replace(tzinfo=UTC)
        filtered.sort(
            key=lambda item: (
                item.accepted_at or minimum,
                item.filing_date,
                item.accession_number,
                item.id,
            ),
            reverse=True,
        )
        return filtered
