from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timezone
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
