from __future__ import annotations

from threading import Lock
from urllib.parse import parse_qs, urlsplit

import pytest

from quantdesk.errors import UpstreamDataError
from quantdesk.models import SecurityMatch
from quantdesk.sec.discovery import DiscoveryFeed


def accession(index: int) -> str:
    return f"0000999999-26-{index:06d}"


def filing_link(accession_number: str, filer_cik: str = "9000001") -> str:
    compact = accession_number.replace("-", "")
    return (
        "https://www.sec.gov/Archives/edgar/data/"
        f"{filer_cik}/{compact}/{accession_number}-index.html"
    )


def submission_url(accession_number: str, filer_cik: str = "9000001") -> str:
    compact = accession_number.replace("-", "")
    return (
        "https://www.sec.gov/Archives/edgar/data/"
        f"{filer_cik}/{compact}/{accession_number}.txt"
    )


def atom_entry(
    accession_number: str,
    *,
    updated: str,
    filed: str = "2026-08-10",
    form: str = "4",
    filer_cik: str = "9000001",
) -> str:
    return f"""
    <entry>
      <id>urn:sec:accession-number={accession_number}</id>
      <updated>{updated}</updated>
      <category term="{form}" />
      <link rel="alternate" href="{filing_link(accession_number, filer_cik)}" />
      <summary type="html">Filed: {filed}</summary>
    </entry>
    """


def atom_feed(*entries: str) -> bytes:
    return (
        '<feed xmlns="http://www.w3.org/2005/Atom">' + "".join(entries) + "</feed>"
    ).encode()


def transaction_xml(
    *,
    code: str = "P",
    transaction_date: str = "2026-08-08",
    title: str = "Common Stock",
    shares: str | None = "10",
    price: str | None = "20",
    derivative: bool = False,
) -> str:
    amount_shares = (
        f"<transactionShares><value>{shares}</value></transactionShares>"
        if shares is not None
        else "<transactionShares />"
    )
    amount_price = (
        f"<transactionPricePerShare><value>{price}</value></transactionPricePerShare>"
        if price is not None
        else "<transactionPricePerShare />"
    )
    tag = "derivativeTransaction" if derivative else "nonDerivativeTransaction"
    return f"""
      <{tag}>
        <securityTitle><value>{title}</value></securityTitle>
        <transactionDate><value>{transaction_date}</value></transactionDate>
        <transactionCoding><transactionCode>{code}</transactionCode></transactionCoding>
        <transactionAmounts>{amount_shares}{amount_price}</transactionAmounts>
        <postTransactionAmounts>
          <sharesOwnedFollowingTransaction><value>100</value></sharesOwnedFollowingTransaction>
        </postTransactionAmounts>
        <ownershipNature><directOrIndirectOwnership><value>D</value></directOrIndirectOwnership></ownershipNature>
      </{tag}>
    """


def ownership_xml(
    *,
    issuer_cik: str,
    owner_ciks: tuple[str, ...] = ("0000000101",),
    transactions: tuple[str, ...],
    form: str = "4",
    period: str = "2026-08-08",
    original_submission_date: str | None = None,
) -> bytes:
    owners = "".join(
        f"""
        <reportingOwner>
          <reportingOwnerId>
            <rptOwnerCik>{owner}</rptOwnerCik>
            <rptOwnerName>Owner {owner}</rptOwnerName>
          </reportingOwnerId>
          <reportingOwnerRelationship><isDirector>1</isDirector></reportingOwnerRelationship>
        </reportingOwner>
        """
        for owner in owner_ciks
    )
    original = (
        f"<dateOfOriginalSubmission>{original_submission_date}</dateOfOriginalSubmission>"
        if original_submission_date
        else ""
    )
    non_derivative = "".join(
        item for item in transactions if "<nonDerivativeTransaction>" in item
    )
    derivative = "".join(
        item for item in transactions if "<derivativeTransaction>" in item
    )
    return f"""
    <ownershipDocument>
      <documentType>{form}</documentType>
      <periodOfReport>{period}</periodOfReport>
      {original}
      <issuer><issuerCik>{issuer_cik}</issuerCik><issuerName>Issuer</issuerName><issuerTradingSymbol>WRONG</issuerTradingSymbol></issuer>
      {owners}
      <nonDerivativeTable>{non_derivative}</nonDerivativeTable>
      <derivativeTable>{derivative}</derivativeTable>
    </ownershipDocument>
    """.encode()


def complete_submission(xml: bytes) -> bytes:
    return (
        b"<SEC-DOCUMENT>\n<DOCUMENT><TYPE>4\n<TEXT><XML>"
        + xml
        + b"</XML></TEXT></DOCUMENT>"
    )


class StubClient:
    user_agent = "Disclosed tests test@example.com"

    def __init__(
        self, *, pages: dict[int, bytes], filings: dict[str, bytes | Exception]
    ):
        self.pages = pages
        self.filings = filings
        self.calls: list[tuple[str, str, int | None]] = []
        self._lock = Lock()

    def get_bytes_uncached(self, url: str):
        with self._lock:
            self.calls.append((url, "sec-current-filings-uncached", None))
        start = int(parse_qs(urlsplit(url).query)["start"][0])
        payload = self.pages.get(start)
        if isinstance(payload, Exception):
            raise payload
        if payload is None:
            raise UpstreamDataError(f"No fixture for {url}")
        return payload

    def get_bytes(self, url: str, *, namespace: str, max_age_seconds: int | None):
        with self._lock:
            self.calls.append((url, namespace, max_age_seconds))
        payload = self.filings.get(url)
        if isinstance(payload, Exception):
            raise payload
        if payload is None:
            raise UpstreamDataError(f"No fixture for {url}")
        return payload


class StubDirectory:
    def __init__(self, matches: dict[str, tuple[SecurityMatch, ...]]):
        self.matches = matches

    def tickers_for_cik(self, cik: str) -> tuple[SecurityMatch, ...]:
        return self.matches.get(cik, ())


def security(cik: str, ticker: str = "EXMP") -> SecurityMatch:
    return SecurityMatch(
        ticker=ticker,
        company_name=f"{ticker} Corporation",
        cik=cik,
        exchange="NYSE",
    )


def test_discovers_latest_unique_accessions_and_aggregates_complete_rows() -> None:
    first = accession(1)
    joint = accession(2)
    updated_first = "2026-08-10T16:30:00-04:00"
    updated_joint = "2026-08-10T16:00:00-04:00"
    client = StubClient(
        pages={
            0: atom_feed(
                atom_entry(first, updated=updated_first),
                atom_entry(first, updated=updated_first),
                atom_entry(joint, updated=updated_joint),
            )
        },
        filings={
            submission_url(first): complete_submission(
                ownership_xml(
                    issuer_cik="0000000001",
                    transactions=(
                        transaction_xml(
                            transaction_date="2026-08-07", shares="10", price="10"
                        ),
                        transaction_xml(
                            transaction_date="2026-08-08", shares="30", price="20"
                        ),
                    ),
                )
            ),
            submission_url(joint): complete_submission(
                ownership_xml(
                    issuer_cik="0000000001",
                    owner_ciks=("0000000201", "0000000202"),
                    transactions=(transaction_xml(shares="5", price="12"),),
                )
            ),
        },
    )
    feed = DiscoveryFeed(
        client,  # type: ignore[arg-type]
        StubDirectory({"0000000001": (security("0000000001"),)}),  # type: ignore[arg-type]
        page_size=10,
    )

    result = feed.discover(side="purchase", limit=10)

    assert result.scope_complete is True
    assert result.entries_seen == 3
    assert result.unique_filings_found == 2
    assert result.filings_considered == result.filings_loaded == 2
    assert [item.accession_number for item in result.items] == [first, joint]
    aggregate = result.items[0]
    assert aggregate.ticker == "EXMP"  # XML issuer CIK, never the filer path CIK.
    assert aggregate.transaction_count == 2
    assert aggregate.transaction_date_start.isoformat() == "2026-08-07"
    assert aggregate.transaction_date_end.isoformat() == "2026-08-08"
    assert aggregate.combined_value == 700
    assert aggregate.combined_shares == 40
    assert aggregate.weighted_price == 17.5
    assert result.items[1].cluster_size == 2
    submission_calls = [
        call for call in client.calls if call[1] == "sec-form4-submission"
    ]
    feed_calls = [
        call for call in client.calls if call[1] == "sec-current-filings-uncached"
    ]
    assert len(feed_calls) == 1
    assert len(submission_calls) == 2
    assert all(call[2] == 604_800 for call in submission_calls)


def test_mixed_security_units_null_shares_and_weighted_price_but_sum_values() -> None:
    filing = accession(3)
    client = StubClient(
        pages={0: atom_feed(atom_entry(filing, updated="2026-08-10T15:00:00-04:00"))},
        filings={
            submission_url(filing): complete_submission(
                ownership_xml(
                    issuer_cik="0000000001",
                    transactions=(
                        transaction_xml(shares="10", price="10"),
                        transaction_xml(
                            title="Stock Option",
                            shares="5",
                            price="20",
                            derivative=True,
                        ),
                        transaction_xml(code="S", shares="10", price="15"),
                        transaction_xml(code="S", shares="5", price=None),
                    ),
                )
            )
        },
    )
    feed = DiscoveryFeed(
        client,  # type: ignore[arg-type]
        StubDirectory({"0000000001": (security("0000000001"),)}),  # type: ignore[arg-type]
        page_size=10,
    )

    result = feed.discover(limit=10)
    item = next(item for item in result.items if item.side == "purchase")
    incomplete = next(item for item in result.items if item.side == "sale")

    assert item.combined_value == 200
    assert item.combined_shares is None
    assert item.weighted_price is None
    assert item.derivative is None
    assert incomplete.combined_value is None
    assert incomplete.combined_shares == 15
    assert incomplete.weighted_price is None


def test_reconciles_amendments_per_xml_issuer_without_cross_company_replacement() -> (
    None
):
    original_a = accession(10)
    original_b = accession(11)
    amendment_a = accession(12)
    owner = ("0000000999",)
    base_transaction = transaction_xml(shares="10", price="10")
    client = StubClient(
        pages={
            0: atom_feed(
                atom_entry(
                    amendment_a, updated="2026-08-10T17:00:00-04:00", form="4/A"
                ),
                atom_entry(original_b, updated="2026-08-10T16:00:00-04:00"),
                atom_entry(original_a, updated="2026-08-10T15:00:00-04:00"),
            )
        },
        filings={
            submission_url(original_a): complete_submission(
                ownership_xml(
                    issuer_cik="0000000001",
                    owner_ciks=owner,
                    transactions=(base_transaction,),
                )
            ),
            submission_url(original_b): complete_submission(
                ownership_xml(
                    issuer_cik="0000000002",
                    owner_ciks=owner,
                    transactions=(base_transaction,),
                )
            ),
            submission_url(amendment_a): complete_submission(
                ownership_xml(
                    issuer_cik="0000000001",
                    owner_ciks=owner,
                    transactions=(transaction_xml(shares="15", price="10"),),
                    form="4/A",
                    original_submission_date="2026-08-10",
                )
            ),
        },
    )
    feed = DiscoveryFeed(
        client,  # type: ignore[arg-type]
        StubDirectory(
            {
                "0000000001": (security("0000000001", "ONE"),),
                "0000000002": (security("0000000002", "TWO"),),
            }
        ),  # type: ignore[arg-type]
        page_size=10,
    )

    result = feed.discover(limit=10)

    assert {(item.ticker, item.accession_number) for item in result.items} == {
        ("ONE", amendment_a),
        ("TWO", original_b),
    }
    assert (
        next(item for item in result.items if item.ticker == "ONE").combined_shares
        == 15
    )


def test_side_filter_does_not_count_zero_match_and_scan_is_bounded_honestly() -> None:
    sale = accession(20)
    purchase = accession(21)
    client = StubClient(
        pages={
            0: atom_feed(
                atom_entry(sale, updated="2026-08-10T17:00:00-04:00"),
                atom_entry(purchase, updated="2026-08-10T16:00:00-04:00"),
            )
        },
        filings={
            submission_url(sale): complete_submission(
                ownership_xml(
                    issuer_cik="0000000001",
                    transactions=(transaction_xml(code="S"),),
                )
            ),
            submission_url(purchase): complete_submission(
                ownership_xml(
                    issuer_cik="0000000001",
                    transactions=(transaction_xml(code="P"),),
                )
            ),
        },
    )
    feed = DiscoveryFeed(
        client,  # type: ignore[arg-type]
        StubDirectory({"0000000001": (security("0000000001"),)}),  # type: ignore[arg-type]
        page_size=2,
        max_filings=1,
    )

    result = feed.discover(side="purchase", limit=1)

    assert result.items == []
    assert result.scope_complete is False
    assert result.unique_filings_found == 2
    assert result.filings_considered == 1
    assert result.items_truncated is True
    assert any("bounded SEC scan limit" in warning for warning in result.warnings)


def test_equal_acceptance_tie_fetches_the_next_atom_page() -> None:
    filings = [accession(30), accession(31), accession(32)]
    updated = "2026-08-10T17:00:00-04:00"
    client = StubClient(
        pages={
            0: atom_feed(*(atom_entry(item, updated=updated) for item in filings[:2])),
            2: atom_feed(atom_entry(filings[2], updated=updated)),
        },
        filings={
            submission_url(item): complete_submission(
                ownership_xml(
                    issuer_cik="0000000001",
                    owner_ciks=(f"0000000{index + 300}",),
                    transactions=(transaction_xml(),),
                )
            )
            for index, item in enumerate(filings)
        },
    )
    feed = DiscoveryFeed(
        client,  # type: ignore[arg-type]
        StubDirectory({"0000000001": (security("0000000001"),)}),  # type: ignore[arg-type]
        page_size=2,
        max_pages=3,
    )

    result = feed.discover(limit=1)

    assert result.feed_pages_loaded == 2
    assert result.filings_loaded == 3
    assert result.scope_complete is True
    assert result.latest_prefix_complete is True
    assert result.stop_reason == "feed_exhausted"
    assert len(result.items) == 1
    assert result.items_truncated is True


def test_proven_latest_cutoff_is_complete_without_full_day_exhaustion() -> None:
    filings = [accession(35), accession(36)]
    client = StubClient(
        pages={
            0: atom_feed(
                atom_entry(filings[0], updated="2026-08-10T17:00:00-04:00"),
                atom_entry(filings[1], updated="2026-08-10T16:00:00-04:00"),
            )
        },
        filings={
            submission_url(item): complete_submission(
                ownership_xml(
                    issuer_cik="0000000001",
                    transactions=(transaction_xml(),),
                )
            )
            for item in filings
        },
    )
    feed = DiscoveryFeed(
        client,  # type: ignore[arg-type]
        StubDirectory({"0000000001": (security("0000000001"),)}),  # type: ignore[arg-type]
        page_size=2,
        max_pages=3,
    )

    result = feed.discover(limit=1)

    assert result.scope_complete is False
    assert result.latest_prefix_complete is True
    assert result.stop_reason == "limit_satisfied"
    assert [item.accession_number for item in result.items] == [filings[0]]


def test_all_malformed_first_atom_page_raises_instead_of_claiming_empty() -> None:
    malformed = """
    <entry>
      <id>urn:sec:missing-accession</id>
      <updated>not-a-date</updated>
      <category term="4" />
    </entry>
    """
    feed = DiscoveryFeed(
        StubClient(pages={0: atom_feed(malformed)}, filings={}),  # type: ignore[arg-type]
        StubDirectory({}),  # type: ignore[arg-type]
        page_size=10,
    )

    with pytest.raises(UpstreamDataError, match="none could be validated"):
        feed.discover(limit=10)


def test_all_malformed_later_atom_page_retains_a_partial_prefix() -> None:
    first = accession(39)
    malformed = """
    <entry>
      <id>urn:sec:missing-accession</id>
      <updated>not-a-date</updated>
      <category term="4" />
    </entry>
    """
    client = StubClient(
        pages={
            0: atom_feed(atom_entry(first, updated="2026-08-10T17:00:00-04:00")),
            1: atom_feed(malformed),
        },
        filings={
            submission_url(first): complete_submission(
                ownership_xml(
                    issuer_cik="0000000001",
                    transactions=(transaction_xml(),),
                )
            )
        },
    )
    feed = DiscoveryFeed(
        client,  # type: ignore[arg-type]
        StubDirectory({"0000000001": (security("0000000001"),)}),  # type: ignore[arg-type]
        page_size=1,
        max_pages=3,
    )

    result = feed.discover(limit=10)

    assert [item.accession_number for item in result.items] == [first]
    assert result.scope_complete is False
    assert result.latest_prefix_complete is False
    assert result.stop_reason == "malformed_feed"


def test_older_filing_date_carryover_is_a_clean_feed_boundary() -> None:
    current = [accession(40), accession(41)]
    older = accession(42)
    client = StubClient(
        pages={
            0: atom_feed(
                atom_entry(current[0], updated="2026-08-10T17:00:00-04:00"),
                atom_entry(current[1], updated="2026-08-10T16:00:00-04:00"),
                atom_entry(
                    older,
                    updated="2026-08-10T15:00:00-04:00",
                    filed="2026-08-09",
                ),
            )
        },
        filings={
            submission_url(item): complete_submission(
                ownership_xml(
                    issuer_cik="0000000001",
                    transactions=(transaction_xml(),),
                )
            )
            for item in current
        },
    )
    feed = DiscoveryFeed(
        client,  # type: ignore[arg-type]
        StubDirectory({"0000000001": (security("0000000001"),)}),  # type: ignore[arg-type]
        page_size=3,
    )

    result = feed.discover(limit=10)

    assert result.entries_seen == 3
    assert result.unique_filings_found == 2
    assert result.filings_loaded == 2
    assert result.scope_complete is True
    assert result.latest_prefix_complete is True
    assert result.stop_reason == "feed_exhausted"


def test_official_date_rollover_between_pages_retains_partial_success() -> None:
    first = accession(50)
    rollover = accession(51)
    client = StubClient(
        pages={
            0: atom_feed(atom_entry(first, updated="2026-08-10T17:00:00-04:00")),
            1: atom_feed(
                atom_entry(
                    rollover,
                    updated="2026-08-11T09:00:00-04:00",
                    filed="2026-08-11",
                )
            ),
        },
        filings={
            submission_url(first): complete_submission(
                ownership_xml(
                    issuer_cik="0000000001",
                    transactions=(transaction_xml(),),
                )
            )
        },
    )
    feed = DiscoveryFeed(
        client,  # type: ignore[arg-type]
        StubDirectory({"0000000001": (security("0000000001"),)}),  # type: ignore[arg-type]
        page_size=1,
        max_pages=3,
    )

    result = feed.discover(limit=10)

    assert result.feed_pages_loaded == 2
    assert result.filings_loaded == 1
    assert [item.accession_number for item in result.items] == [first]
    assert result.scope_complete is False
    assert result.latest_prefix_complete is False
    assert result.stop_reason == "official_date_changed"


def test_acceptance_order_regression_between_pages_is_partial() -> None:
    first = accession(60)
    regressed = accession(61)
    client = StubClient(
        pages={
            0: atom_feed(atom_entry(first, updated="2026-08-10T17:00:00-04:00")),
            1: atom_feed(atom_entry(regressed, updated="2026-08-10T17:30:00-04:00")),
        },
        filings={
            submission_url(first): complete_submission(
                ownership_xml(
                    issuer_cik="0000000001",
                    transactions=(transaction_xml(),),
                )
            )
        },
    )
    feed = DiscoveryFeed(
        client,  # type: ignore[arg-type]
        StubDirectory({"0000000001": (security("0000000001"),)}),  # type: ignore[arg-type]
        page_size=1,
        max_pages=3,
    )

    result = feed.discover(limit=10)

    assert result.filings_loaded == 1
    assert result.scope_complete is False
    assert result.latest_prefix_complete is False
    assert result.stop_reason == "order_regression"


def test_systemic_circuit_retains_success_and_counts_unfinished_filings() -> None:
    filings = [accession(index) for index in range(70, 74)]
    client = StubClient(
        pages={
            0: atom_feed(
                *(
                    atom_entry(
                        item,
                        updated=f"2026-08-10T{17 - index}:00:00-04:00",
                    )
                    for index, item in enumerate(filings)
                )
            )
        },
        filings={
            submission_url(filings[0]): complete_submission(
                ownership_xml(
                    issuer_cik="0000000001",
                    transactions=(transaction_xml(),),
                )
            ),
            submission_url(filings[1]): UpstreamDataError("HTTP 403 SEC_USER_AGENT"),
            submission_url(filings[2]): UpstreamDataError("HTTP 403 SEC_USER_AGENT"),
            submission_url(filings[3]): complete_submission(
                ownership_xml(
                    issuer_cik="0000000001",
                    transactions=(transaction_xml(),),
                )
            ),
        },
    )
    feed = DiscoveryFeed(
        client,  # type: ignore[arg-type]
        StubDirectory({"0000000001": (security("0000000001"),)}),  # type: ignore[arg-type]
        page_size=4,
        fetch_workers=1,
    )

    result = feed.discover(limit=10)

    assert [item.accession_number for item in result.items] == [filings[0]]
    assert result.filings_considered == 4
    assert result.filings_loaded == 1
    assert result.filings_failed == 3
    assert result.scope_complete is False
    assert result.latest_prefix_complete is False
    assert result.stop_reason == "systemic_filing_failure"


def test_zero_ps_amendment_marks_reconciliation_unresolved() -> None:
    original = accession(80)
    amendment = accession(81)
    client = StubClient(
        pages={
            0: atom_feed(
                atom_entry(
                    amendment,
                    updated="2026-08-10T17:00:00-04:00",
                    form="4/A",
                ),
                atom_entry(original, updated="2026-08-10T16:00:00-04:00"),
            )
        },
        filings={
            submission_url(original): complete_submission(
                ownership_xml(
                    issuer_cik="0000000001",
                    transactions=(transaction_xml(),),
                )
            ),
            submission_url(amendment): complete_submission(
                ownership_xml(
                    issuer_cik="0000000001",
                    transactions=(transaction_xml(code="A"),),
                    form="4/A",
                    original_submission_date="2026-08-10",
                )
            ),
        },
    )
    feed = DiscoveryFeed(
        client,  # type: ignore[arg-type]
        StubDirectory({"0000000001": (security("0000000001"),)}),  # type: ignore[arg-type]
        page_size=10,
    )

    result = feed.discover(limit=10)

    assert [item.accession_number for item in result.items] == [original]
    assert result.scope_complete is False
    assert result.latest_prefix_complete is False
    assert result.stop_reason == "unresolved_amendment"
    assert any(
        "correction status" in warning or "is unresolved" in warning
        for warning in result.warnings
    )
