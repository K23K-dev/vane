from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from quantdesk.errors import UpstreamDataError
from quantdesk.sec.parser import parse_form4_xml
from quantdesk.sec.repository import FilingReference, InsiderRepository

FIXTURES = Path(__file__).parent / "fixtures"


def parsed_fixture(
    name: str,
    *,
    accession: str,
    form: str,
    accepted_at: datetime | None = None,
):
    return parse_form4_xml(
        (FIXTURES / name).read_bytes(),
        accession_number=accession,
        filing_url=f"https://www.sec.gov/Archives/{accession}-index.html",
        form=form,
        filing_date=date(2026, 7, 17),
        accepted_at=accepted_at or datetime(2026, 7, 17, 21, tzinfo=timezone.utc),
    )


def filing_reference(
    index: int,
    *,
    form: str = "4",
    report_date: date | None = None,
) -> FilingReference:
    filing_date = date(2026, 1, 1) + timedelta(days=index)
    return FilingReference(
        accession_number=f"0000000000-26-{index:06d}",
        filing_date=filing_date,
        accepted_at=datetime(2026, 1, 1, 20, tzinfo=timezone.utc)
        + timedelta(days=index),
        report_date=report_date or filing_date,
        form=form,
        primary_document="form4.xml",
    )


def parsed_reference(reference: FilingReference):
    filing = parsed_fixture(
        "form4_amendment.xml" if reference.form == "4/A" else "form4_original.xml",
        accession=reference.accession_number,
        form=reference.form,
        accepted_at=reference.accepted_at,
    )
    return replace(
        filing,
        filing_date=reference.filing_date,
        period_of_report=reference.report_date,
    )


def test_amendment_replaces_matching_original_transaction_slot() -> None:
    original = parsed_fixture(
        "form4_original.xml", accession="0000000000-26-000001", form="4"
    )
    amendment = parsed_fixture(
        "form4_amendment.xml", accession="0000000000-26-000002", form="4/A"
    )

    original_events = InsiderRepository._to_events(original)
    amendment_events = InsiderRepository._to_events(amendment)
    deduplicated, replacement_count, warnings = InsiderRepository._deduplicate(
        original_events + amendment_events
    )

    assert replacement_count == 1
    assert len(deduplicated) == 1
    assert deduplicated[0].form == "4/A"
    assert str(deduplicated[0].shares) == "1250"
    assert warnings == ()


def test_separate_non_amended_filings_are_not_collapsed() -> None:
    first = parsed_fixture(
        "form4_original.xml", accession="0000000000-26-000001", form="4"
    )
    second = parsed_fixture(
        "form4_original.xml", accession="0000000000-26-000002", form="4"
    )

    deduplicated, replacement_count, warnings = InsiderRepository._deduplicate(
        InsiderRepository._to_events(first) + InsiderRepository._to_events(second)
    )

    assert replacement_count == 0
    assert len(deduplicated) == 2
    assert warnings == ()


def test_later_independent_form4_survives_an_earlier_amendment() -> None:
    original = parsed_fixture(
        "form4_original.xml",
        accession="0000000000-26-000001",
        form="4",
        accepted_at=datetime(2026, 7, 17, 20, tzinfo=timezone.utc),
    )
    amendment = parsed_fixture(
        "form4_amendment.xml",
        accession="0000000000-26-000002",
        form="4/A",
        accepted_at=datetime(2026, 7, 18, 20, tzinfo=timezone.utc),
    )
    later_independent = parsed_fixture(
        "form4_original.xml",
        accession="0000000000-26-000003",
        form="4",
        accepted_at=datetime(2026, 7, 19, 20, tzinfo=timezone.utc),
    )

    deduplicated, replacement_count, warnings = InsiderRepository._deduplicate(
        InsiderRepository._to_events(original)
        + InsiderRepository._to_events(amendment)
        + InsiderRepository._to_events(later_independent)
    )

    assert replacement_count == 1
    assert {event.accession_number for event in deduplicated} == {
        "0000000000-26-000002",
        "0000000000-26-000003",
    }
    assert warnings == ()


def test_amendment_can_correct_purchase_code_to_sale() -> None:
    original = parsed_fixture(
        "form4_original.xml", accession="0000000000-26-000001", form="4"
    )
    amendment = parsed_fixture(
        "form4_amendment.xml", accession="0000000000-26-000002", form="4/A"
    )
    original_events = InsiderRepository._to_events(original)
    corrected_events = [
        replace(event, code="S") for event in InsiderRepository._to_events(amendment)
    ]

    deduplicated, replacement_count, warnings = InsiderRepository._deduplicate(
        original_events + corrected_events
    )

    assert replacement_count == 1
    assert [event.code for event in deduplicated] == ["S"]
    assert warnings == ()


def test_ambiguous_amendment_keeps_all_rows_and_surfaces_warning() -> None:
    first = parsed_fixture(
        "form4_original.xml",
        accession="0000000000-26-000001",
        form="4",
        accepted_at=datetime(2026, 7, 15, 20, tzinfo=timezone.utc),
    )
    second = parsed_fixture(
        "form4_original.xml",
        accession="0000000000-26-000002",
        form="4",
        accepted_at=datetime(2026, 7, 16, 20, tzinfo=timezone.utc),
    )
    amendment = parsed_fixture(
        "form4_amendment.xml",
        accession="0000000000-26-000003",
        form="4/A",
        accepted_at=datetime(2026, 7, 17, 20, tzinfo=timezone.utc),
    )

    deduplicated, replacement_count, warnings = InsiderRepository._deduplicate(
        InsiderRepository._to_events(first)
        + InsiderRepository._to_events(second)
        + InsiderRepository._to_events(amendment)
    )

    assert replacement_count == 0
    assert len(deduplicated) == 3
    assert any("ambiguous" in warning for warning in warnings)


def test_corrected_contents_cannot_select_wrong_independent_filing() -> None:
    original = parsed_fixture(
        "form4_original.xml",
        accession="0000000000-26-000001",
        form="4",
        accepted_at=datetime(2026, 7, 15, 20, tzinfo=timezone.utc),
    )
    independent = parsed_fixture(
        "form4_amendment.xml",
        accession="0000000000-26-000002",
        form="4/A",
        accepted_at=datetime(2026, 7, 16, 20, tzinfo=timezone.utc),
    )
    amendment = parsed_fixture(
        "form4_amendment.xml",
        accession="0000000000-26-000003",
        form="4/A",
        accepted_at=datetime(2026, 7, 17, 20, tzinfo=timezone.utc),
    )
    independent_events = [
        replace(event, form="4", code="S")
        for event in InsiderRepository._to_events(independent)
    ]
    amendment_events = [
        replace(event, code="S") for event in InsiderRepository._to_events(amendment)
    ]

    deduplicated, replacement_count, warnings = InsiderRepository._deduplicate(
        InsiderRepository._to_events(original) + independent_events + amendment_events
    )

    assert replacement_count == 0
    assert [(event.accession_number, event.code) for event in deduplicated] == [
        ("0000000000-26-000001", "P"),
        ("0000000000-26-000002", "S"),
        ("0000000000-26-000003", "S"),
    ]
    assert any("ambiguous" in warning for warning in warnings)


def test_submission_columns_filter_form_and_date() -> None:
    columns = {
        "accessionNumber": ["one", "two", "three", "four"],
        "form": ["4", "8-K", "4/A", "4"],
        "filingDate": ["2026-01-02", "2026-02-01", "2026-03-01", "2025-01-01"],
        "acceptanceDateTime": [
            "2026-01-02T21:00:00Z",
            "2026-02-01T21:00:00Z",
            "2026-03-01T21:00:00Z",
            "2025-01-01T21:00:00Z",
        ],
        "reportDate": ["2026-01-01"] * 4,
        "primaryDocument": ["xslF345X06/form4.xml"] * 4,
    }

    references = InsiderRepository._references_from_columns(
        columns, start_date=date(2026, 1, 1)
    )

    assert [reference.accession_number for reference in references] == ["one", "three"]
    assert references[0].primary_document == "xslF345X06/form4.xml"
    assert references[0].accepted_at == datetime(2026, 1, 2, 21, tzinfo=timezone.utc)


def test_all_filing_download_failures_surface_as_upstream_error(monkeypatch) -> None:
    repository = InsiderRepository(client=None)  # type: ignore[arg-type]
    reference = FilingReference(
        accession_number="0000000000-26-000001",
        filing_date=date(2026, 1, 2),
        accepted_at=None,
        report_date=date(2026, 1, 1),
        form="4",
        primary_document="form4.xml",
    )
    monkeypatch.setattr(
        repository, "_filing_references", lambda *args, **kwargs: [reference]
    )

    def rejected(*args, **kwargs):
        raise UpstreamDataError("SEC HTTP 403; check SEC_USER_AGENT")

    monkeypatch.setattr(repository, "_fetch_filing", rejected)

    with pytest.raises(UpstreamDataError, match="SEC_USER_AGENT"):
        repository.events_for_cik("1", start_date=date(2026, 1, 1))


def test_repeated_sec_403_trips_bounded_fetch_circuit(monkeypatch) -> None:
    repository = InsiderRepository(
        client=None,  # type: ignore[arg-type]
        fetch_workers=4,
    )
    references = [
        FilingReference(
            accession_number=f"0000000000-26-{index:06d}",
            filing_date=date(2026, 1, 2),
            accepted_at=None,
            report_date=date(2026, 1, 1),
            form="4",
            primary_document="form4.xml",
        )
        for index in range(100)
    ]
    monkeypatch.setattr(
        repository, "_filing_references", lambda *args, **kwargs: references
    )
    calls = 0

    def rejected(*args, **kwargs):
        nonlocal calls
        calls += 1
        raise UpstreamDataError(
            "SEC rejected archive request with HTTP 403. Check SEC_USER_AGENT."
        )

    monkeypatch.setattr(repository, "_fetch_filing", rejected)

    with pytest.raises(UpstreamDataError, match="repeated systemic failures"):
        repository.events_for_cik("1", start_date=date(2026, 1, 1))

    assert calls <= repository.fetch_workers + 1


class RejectArchiveClient:
    def __init__(self) -> None:
        self.calls = 0

    def get_bytes(self, *args, **kwargs):
        self.calls += 1
        raise UpstreamDataError(
            "SEC rejected archive request with HTTP 403. Check SEC_USER_AGENT."
        )


def test_one_archive_403_does_not_try_every_candidate_url() -> None:
    client = RejectArchiveClient()
    repository = InsiderRepository(client=client)  # type: ignore[arg-type]
    reference = FilingReference(
        accession_number="0000000000-26-000001",
        filing_date=date(2026, 1, 2),
        accepted_at=None,
        report_date=date(2026, 1, 1),
        form="4",
        primary_document="xslF345X06/form4.xml",
    )

    with pytest.raises(UpstreamDataError, match="HTTP 403"):
        repository._fetch_filing("1", reference)

    assert client.calls == 1


class OlderPageFailureClient:
    def get_json(self, url: str, **kwargs):
        if url.endswith("CIK0000000001.json"):
            return {
                "filings": {
                    "recent": {
                        "accessionNumber": ["recent"],
                        "form": ["4"],
                        "filingDate": ["2026-01-02"],
                        "acceptanceDateTime": ["2026-01-02T21:00:00Z"],
                        "reportDate": ["2026-01-01"],
                        "primaryDocument": ["form4.xml"],
                    },
                    "files": [
                        {
                            "name": "CIK0000000001-submissions-001.json",
                            "filingTo": "2025-12-31",
                        }
                    ],
                }
            }
        raise UpstreamDataError("older page temporarily unavailable")


def test_optional_older_page_failure_retains_recent_references() -> None:
    repository = InsiderRepository(
        client=OlderPageFailureClient(),  # type: ignore[arg-type]
    )
    warnings: list[str] = []

    references = repository._filing_references("1", start_date=None, warnings=warnings)

    assert [reference.accession_number for reference in references] == ["recent"]
    assert any(
        "older" in warning.lower() and "recent filings were retained" in warning
        for warning in warnings
    )


def test_event_limit_stops_after_a_contiguous_newest_window(monkeypatch) -> None:
    repository = InsiderRepository(
        client=None,  # type: ignore[arg-type]
        fetch_workers=1,
    )
    references = [filing_reference(index) for index in range(40)]
    calls: list[str] = []
    monkeypatch.setattr(
        repository, "_filing_references", lambda *args, **kwargs: references
    )

    def fetched(cik, reference):
        calls.append(reference.accession_number)
        return parsed_reference(reference)

    monkeypatch.setattr(repository, "_fetch_filing", fetched)

    result = repository.events_for_cik("1", start_date=None, event_limit=10)

    assert set(calls) == {
        reference.accession_number for reference in references[-16:]
    }
    assert result.filings_considered == 16
    assert len(result.events) == 16
    assert result.event_count_exact is False


def test_event_limit_exhausts_sparse_history_for_an_exact_count(monkeypatch) -> None:
    repository = InsiderRepository(
        client=None,  # type: ignore[arg-type]
        fetch_workers=1,
    )
    references = [filing_reference(index) for index in range(10)]
    calls: list[str] = []
    monkeypatch.setattr(
        repository, "_filing_references", lambda *args, **kwargs: references
    )

    def fetched(cik, reference):
        calls.append(reference.accession_number)
        return parsed_reference(reference)

    monkeypatch.setattr(repository, "_fetch_filing", fetched)

    result = repository.events_for_cik("1", start_date=None, event_limit=10)

    assert len(calls) == len(references)
    assert len(result.events) == len(references)
    assert result.event_count_exact is True


def test_zero_event_filings_do_not_satisfy_the_event_limit(monkeypatch) -> None:
    repository = InsiderRepository(
        client=None,  # type: ignore[arg-type]
        fetch_workers=1,
    )
    references = [filing_reference(index) for index in range(40)]
    calls: list[str] = []
    monkeypatch.setattr(
        repository, "_filing_references", lambda *args, **kwargs: references
    )

    def fetched(cik, reference):
        calls.append(reference.accession_number)
        filing = parsed_reference(reference)
        return (
            replace(filing, transactions=())
            if reference in references[-8:]
            else filing
        )

    monkeypatch.setattr(repository, "_fetch_filing", fetched)

    result = repository.events_for_cik("1", start_date=None, event_limit=5)

    assert len(calls) == 24
    assert len(result.events) == 16
    assert result.event_count_exact is False


def test_limited_scan_fetches_original_needed_by_recent_amendment(monkeypatch) -> None:
    repository = InsiderRepository(
        client=None,  # type: ignore[arg-type]
        fetch_workers=1,
    )
    family_period = date(2025, 12, 20)
    references = [filing_reference(index) for index in range(12)]
    references[0] = filing_reference(0, report_date=family_period)
    references[11] = filing_reference(
        11, form="4/A", report_date=family_period
    )
    calls: list[str] = []
    monkeypatch.setattr(
        repository, "_filing_references", lambda *args, **kwargs: references
    )

    def fetched(cik, reference):
        calls.append(reference.accession_number)
        return parsed_reference(reference)

    monkeypatch.setattr(repository, "_fetch_filing", fetched)

    result = repository.events_for_cik("1", start_date=None, event_limit=5)

    assert references[0].accession_number in calls
    assert all(reference.accession_number not in calls for reference in references[1:4])
    assert references[0].accession_number not in {
        event.accession_number for event in result.events
    }
    assert references[11].accession_number in {
        event.accession_number for event in result.events
    }
    assert any(
        "Applied 1 Form 4/A correction" in warning for warning in result.warnings
    )
    assert result.event_count_exact is False


def test_limited_scan_preserves_ambiguous_amendment_families(monkeypatch) -> None:
    repository = InsiderRepository(
        client=None,  # type: ignore[arg-type]
        fetch_workers=1,
    )
    family_period = date(2025, 12, 20)
    references = [filing_reference(index) for index in range(12)]
    references[0] = filing_reference(0, report_date=family_period)
    references[1] = filing_reference(1, report_date=family_period)
    references[11] = filing_reference(
        11, form="4/A", report_date=family_period
    )
    calls: list[str] = []
    monkeypatch.setattr(
        repository, "_filing_references", lambda *args, **kwargs: references
    )

    def fetched(cik, reference):
        calls.append(reference.accession_number)
        return parsed_reference(reference)

    monkeypatch.setattr(repository, "_fetch_filing", fetched)

    result = repository.events_for_cik("1", start_date=None, event_limit=5)

    result_accessions = {event.accession_number for event in result.events}
    assert references[0].accession_number in result_accessions
    assert references[1].accession_number in result_accessions
    assert references[11].accession_number in result_accessions
    assert all(reference.accession_number not in calls for reference in references[2:4])
    assert any("ambiguous" in warning for warning in result.warnings)
    assert result.event_count_exact is False


def test_amendment_without_period_forces_complete_scan(monkeypatch) -> None:
    repository = InsiderRepository(
        client=None,  # type: ignore[arg-type]
        fetch_workers=1,
    )
    references = [filing_reference(index) for index in range(12)]
    references[11] = filing_reference(11, form="4/A")
    calls: list[str] = []
    monkeypatch.setattr(
        repository, "_filing_references", lambda *args, **kwargs: references
    )

    def fetched(cik, reference):
        calls.append(reference.accession_number)
        filing = parsed_reference(reference)
        if reference.form == "4/A":
            return replace(filing, period_of_report=None)
        return filing

    monkeypatch.setattr(repository, "_fetch_filing", fetched)

    result = repository.events_for_cik("1", start_date=None, event_limit=5)

    assert len(calls) == len(references)
    assert result.event_count_exact is True


def test_amendment_context_does_not_replace_the_contiguous_stop_window(
    monkeypatch,
) -> None:
    repository = InsiderRepository(
        client=None,  # type: ignore[arg-type]
        fetch_workers=1,
    )
    family_period = date(2025, 12, 20)
    references = [filing_reference(index) for index in range(12)]
    references[0] = filing_reference(0, report_date=family_period)
    references[11] = filing_reference(
        11, form="4/A", report_date=family_period
    )
    calls: list[str] = []
    monkeypatch.setattr(
        repository, "_filing_references", lambda *args, **kwargs: references
    )

    def fetched(cik, reference):
        calls.append(reference.accession_number)
        filing = parsed_reference(reference)
        if reference is references[0]:
            transaction = filing.transactions[0]
            filing = replace(
                filing,
                transactions=tuple(
                    replace(transaction, row_index=index) for index in range(10)
                ),
            )
        return filing

    monkeypatch.setattr(repository, "_fetch_filing", fetched)

    result = repository.events_for_cik("1", start_date=None, event_limit=8)

    assert len(calls) == len(references)
    assert result.event_count_exact is True


def test_exact_limit_with_older_empty_tail_requires_exhaustion(monkeypatch) -> None:
    repository = InsiderRepository(
        client=None,  # type: ignore[arg-type]
        fetch_workers=1,
    )
    references = [filing_reference(index) for index in range(20)]
    calls: list[str] = []
    monkeypatch.setattr(
        repository, "_filing_references", lambda *args, **kwargs: references
    )

    def fetched(cik, reference):
        calls.append(reference.accession_number)
        filing = parsed_reference(reference)
        return (
            replace(filing, transactions=())
            if reference in references[:10]
            else filing
        )

    monkeypatch.setattr(repository, "_fetch_filing", fetched)

    result = repository.events_for_cik("1", start_date=None, event_limit=10)

    assert len(calls) == len(references)
    assert len(result.events) == 10
    assert result.event_count_exact is True


def test_multirow_filing_satisfies_event_limit_atomically(monkeypatch) -> None:
    repository = InsiderRepository(
        client=None,  # type: ignore[arg-type]
        fetch_workers=1,
    )
    references = [filing_reference(index) for index in range(40)]
    calls: list[str] = []
    monkeypatch.setattr(
        repository, "_filing_references", lambda *args, **kwargs: references
    )

    def fetched(cik, reference):
        calls.append(reference.accession_number)
        filing = parsed_reference(reference)
        if reference is references[-1]:
            transaction = filing.transactions[0]
            return replace(
                filing,
                transactions=tuple(
                    replace(transaction, row_index=index) for index in range(11)
                ),
            )
        return filing

    monkeypatch.setattr(repository, "_fetch_filing", fetched)

    limited = repository.events_for_cik("1", start_date=None, event_limit=10)
    limited_calls = len(calls)
    calls.clear()
    exhaustive = repository.events_for_cik("1", start_date=None)

    assert limited_calls == 8
    assert limited.events[-10:] == exhaustive.events[-10:]
    assert limited.event_count_exact is False


def test_limited_scan_matches_exhaustive_latest_events_exactly(monkeypatch) -> None:
    repository = InsiderRepository(
        client=None,  # type: ignore[arg-type]
        fetch_workers=1,
    )
    family_period = date(2025, 12, 20)
    references = [filing_reference(index) for index in range(320)]
    references[0] = filing_reference(0, report_date=family_period)
    references[-1] = filing_reference(
        len(references) - 1,
        form="4/A",
        report_date=family_period,
    )
    calls: list[str] = []
    monkeypatch.setattr(
        repository, "_filing_references", lambda *args, **kwargs: references
    )

    def fetched(cik, reference):
        calls.append(reference.accession_number)
        filing = parsed_reference(reference)
        index = references.index(reference)
        if index % 19 == 0 and index not in {0, len(references) - 1}:
            return replace(filing, transactions=())
        if index % 13 == 0 and reference.form == "4":
            transaction = filing.transactions[0]
            filing = replace(
                filing,
                transactions=tuple(
                    replace(transaction, row_index=row) for row in range(3)
                ),
            )
        if index % 2 and filing.transactions:
            filing = replace(
                filing,
                transactions=tuple(
                    replace(transaction, code="S")
                    for transaction in filing.transactions
                ),
            )
        return filing

    monkeypatch.setattr(repository, "_fetch_filing", fetched)

    exhaustive = repository.events_for_cik("1", start_date=None)
    exhaustive_calls = len(calls)
    calls.clear()
    limited = repository.events_for_cik("1", start_date=None, event_limit=250)

    assert limited.events[-250:] == exhaustive.events[-250:]
    assert len(calls) < exhaustive_calls
    assert limited.warnings == exhaustive.warnings
    assert limited.event_count_exact is False


def test_missing_original_report_date_forces_amendment_context_scan(
    monkeypatch,
) -> None:
    repository = InsiderRepository(
        client=None,  # type: ignore[arg-type]
        fetch_workers=1,
    )
    family_period = date(2025, 12, 20)
    references = [filing_reference(index) for index in range(12)]
    references[0] = replace(references[0], report_date=None)
    references[11] = filing_reference(
        11, form="4/A", report_date=family_period
    )
    calls: list[str] = []
    monkeypatch.setattr(
        repository, "_filing_references", lambda *args, **kwargs: references
    )

    def fetched(cik, reference):
        calls.append(reference.accession_number)
        filing = parsed_reference(reference)
        if reference is references[0]:
            return replace(filing, period_of_report=family_period)
        return filing

    monkeypatch.setattr(repository, "_fetch_filing", fetched)

    result = repository.events_for_cik("1", start_date=None, event_limit=5)

    assert len(calls) == len(references)
    assert references[0].accession_number not in {
        event.accession_number for event in result.events
    }
    assert result.event_count_exact is True
