from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from quantdesk.models import PriceBar, SecurityMatch
from quantdesk.prices.base import PriceHistoryResult
from quantdesk.sec.repository import FilingEventsResult, RawInsiderEvent
from quantdesk.service import (
    FILING_BOUNDARY_LOOKBACK_DAYS,
    MAX_CHART_EVENTS,
    ChartService,
)


def event(*, accepted_at: datetime | None, filing_date: date = date(2026, 7, 10)):
    return RawInsiderEvent(
        id="event",
        accession_number="0000000000-26-000001",
        filing_url="https://www.sec.gov/Archives/example-index.html",
        form="4",
        code="P",
        transaction_date=date(2026, 7, 7),
        filing_date=filing_date,
        accepted_at=accepted_at,
        insider_name="DOE JANE",
        role="Director",
        security_title="Common Stock",
        shares=Decimal("100"),
        price=Decimal("10"),
        value=Decimal("1000"),
        post_transaction_shares=Decimal("500"),
        ownership="D",
        nature_of_ownership=None,
        derivative=False,
        period_of_report=date(2026, 7, 7),
        owner_key=("DOE",),
        correction_slot=("slot",),
    )


def test_after_close_acceptance_moves_marker_to_next_actual_session() -> None:
    sessions = [date(2026, 7, 10), date(2026, 7, 13)]
    after_close = datetime(2026, 7, 10, 21, 30, tzinfo=timezone.utc)

    marker, exact = ChartService._marker_date(event(accepted_at=after_close), sessions)

    assert marker == date(2026, 7, 13)
    assert exact is True


def test_premarket_acceptance_uses_same_actual_session() -> None:
    sessions = [date(2026, 7, 10), date(2026, 7, 13)]
    premarket = datetime(2026, 7, 10, 12, 30, tzinfo=timezone.utc)

    marker, exact = ChartService._marker_date(event(accepted_at=premarket), sessions)

    assert marker == date(2026, 7, 10)
    assert exact is True


def test_missing_acceptance_is_conservatively_next_session() -> None:
    sessions = [date(2026, 7, 10), date(2026, 7, 13)]

    marker, exact = ChartService._marker_date(event(accepted_at=None), sessions)

    assert marker == date(2026, 7, 13)
    assert exact is True


def test_marker_never_falls_back_to_transaction_date() -> None:
    marker, exact = ChartService._marker_date(
        event(
            accepted_at=datetime(2026, 7, 10, 22, tzinfo=timezone.utc),
            filing_date=date(2026, 7, 10),
        ),
        [],
    )

    assert marker > date(2026, 7, 10)
    assert marker != date(2026, 7, 7)
    assert exact is False


def test_future_premarket_filing_keeps_same_day_public_marker() -> None:
    marker, exact = ChartService._marker_date(
        event(accepted_at=datetime(2026, 7, 13, 12, 0, tzinfo=timezone.utc)),
        [date(2026, 7, 10)],
    )

    assert marker == date(2026, 7, 13)
    assert exact is False


def price_bar(session: date) -> PriceBar:
    return PriceBar(
        date=session,
        open=100,
        high=102,
        low=99,
        close=101,
        volume=1_000,
    )


class StubDirectory:
    def __init__(self, securities: tuple[SecurityMatch, ...]) -> None:
        self.securities = securities

    def resolve(self, ticker: str) -> SecurityMatch:
        return next(item for item in self.securities if item.ticker == ticker)

    def tickers_for_cik(self, cik: str) -> tuple[SecurityMatch, ...]:
        return tuple(item for item in self.securities if item.cik == cik)


class StubPrices:
    def __init__(self, result: PriceHistoryResult) -> None:
        self.result = result

    def history(self, ticker: str, chart_range: str) -> PriceHistoryResult:
        return self.result


class StubInsiders:
    def __init__(
        self,
        events: tuple[RawInsiderEvent, ...],
        *,
        event_count_exact: bool = True,
    ) -> None:
        self.events = events
        self.event_count_exact = event_count_exact
        self.start_date: date | None = None
        self.event_limit: int | None = None
        self.calls = 0

    def events_for_cik(
        self,
        cik: str,
        *,
        start_date: date | None,
        event_limit: int | None = None,
    ) -> FilingEventsResult:
        self.calls += 1
        self.start_date = start_date
        self.event_limit = event_limit
        return FilingEventsResult(
            events=self.events,
            warnings=(),
            filings_considered=len(self.events),
            event_count_exact=self.event_count_exact,
        )


def build_service(
    *,
    securities: tuple[SecurityMatch, ...],
    prices: PriceHistoryResult,
    events: tuple[RawInsiderEvent, ...],
    event_count_exact: bool = True,
) -> tuple[ChartService, StubInsiders]:
    insiders = StubInsiders(events, event_count_exact=event_count_exact)
    service = ChartService(
        directory=StubDirectory(securities),  # type: ignore[arg-type]
        insiders=insiders,  # type: ignore[arg-type]
        prices=StubPrices(prices),  # type: ignore[arg-type]
    )
    return service, insiders


def test_chart_looks_back_and_keeps_after_close_boundary_marker() -> None:
    security = SecurityMatch(
        ticker="EXMP", company_name="Example", cik="0000000001", exchange="Nasdaq"
    )
    first_visible = date(2026, 7, 13)
    prices = PriceHistoryResult(
        bars=(price_bar(first_visible),),
        context_bars=(price_bar(date(2026, 7, 10)),),
        source="fixture",
        currency="USD",
    )
    boundary_event = event(
        accepted_at=datetime(2026, 7, 10, 21, 30, tzinfo=timezone.utc)
    )
    service, insiders = build_service(
        securities=(security,), prices=prices, events=(boundary_event,)
    )

    chart = service.chart("EXMP", "1y")

    assert insiders.start_date == first_visible - timedelta(
        days=FILING_BOUNDARY_LOOKBACK_DAYS
    )
    assert insiders.event_limit == MAX_CHART_EVENTS
    assert [item.marker_date for item in chart.events] == [first_visible]


def test_chart_serializes_reporting_owner_keys() -> None:
    security = SecurityMatch(
        ticker="EXMP", company_name="Example", cik="0000000001", exchange="Nasdaq"
    )
    session = date(2026, 7, 10)
    prices = PriceHistoryResult(
        bars=(price_bar(session),),
        source="fixture",
        currency="USD",
    )
    reporting_owner_event = replace(
        event(accepted_at=datetime(2026, 7, 10, 12, 0, tzinfo=timezone.utc)),
        owner_key=("0000000007", "0000000008"),
    )
    service, _ = build_service(
        securities=(security,), prices=prices, events=(reporting_owner_event,)
    )

    chart = service.chart("EXMP", "1y")

    assert chart.events[0].owner_keys == ["0000000007", "0000000008"]
    assert chart.model_dump(mode="json")["events"][0]["owner_keys"] == [
        "0000000007",
        "0000000008",
    ]


def test_chart_excludes_pre_boundary_marker_using_context_session() -> None:
    security = SecurityMatch(
        ticker="EXMP", company_name="Example", cik="0000000001", exchange="Nasdaq"
    )
    prices = PriceHistoryResult(
        bars=(price_bar(date(2026, 7, 13)),),
        context_bars=(price_bar(date(2026, 7, 10)),),
        source="fixture",
        currency="USD",
    )
    already_public = event(
        accepted_at=datetime(2026, 7, 10, 12, 30, tzinfo=timezone.utc)
    )
    service, _ = build_service(
        securities=(security,), prices=prices, events=(already_public,)
    )

    chart = service.chart("EXMP", "1y")

    assert chart.events == []


def test_chart_preserves_event_public_after_last_price_bar() -> None:
    security = SecurityMatch(
        ticker="EXMP", company_name="Example", cik="0000000001", exchange="Nasdaq"
    )
    prices = PriceHistoryResult(
        bars=(price_bar(date(2026, 7, 10)),),
        source="fixture",
        currency="USD",
    )
    future_event = event(accepted_at=datetime(2026, 7, 10, 22, 0, tzinfo=timezone.utc))
    service, _ = build_service(
        securities=(security,), prices=prices, events=(future_event,)
    )

    chart = service.chart("EXMP", "1y")

    assert chart.events[0].marker_date == date(2026, 7, 13)
    assert any("after the latest price bar" in warning for warning in chart.warnings)


def test_multi_class_cik_suppresses_ambiguous_overlays() -> None:
    goog = SecurityMatch(
        ticker="GOOG", company_name="Alphabet Inc.", cik="0001652044", exchange="Nasdaq"
    )
    googl = SecurityMatch(
        ticker="GOOGL",
        company_name="Alphabet Inc.",
        cik="0001652044",
        exchange="Nasdaq",
    )
    prices = PriceHistoryResult(
        bars=(price_bar(date(2026, 7, 10)),),
        source="fixture",
        currency="USD",
    )
    service, insiders = build_service(
        securities=(goog, googl),
        prices=prices,
        events=(event(accepted_at=None),),
    )

    chart = service.chart("GOOG", "1y")

    assert chart.events == []
    assert insiders.calls == 0
    assert any(
        "share classes" in warning and "GOOG, GOOGL" in warning
        for warning in chart.warnings
    )


def test_chart_keeps_only_the_250_most_recent_public_transactions() -> None:
    security = SecurityMatch(
        ticker="EXMP", company_name="Example", cik="0000000001", exchange="Nasdaq"
    )
    session = date(2026, 7, 10)
    prices = PriceHistoryResult(
        bars=(price_bar(session),),
        source="fixture",
        currency="USD",
    )
    accepted_at = datetime(2026, 7, 10, 12, 0, tzinfo=timezone.utc)
    raw_events = tuple(
        replace(
            event(accepted_at=accepted_at + timedelta(seconds=index)),
            id=f"event-{index:04d}",
        )
        for index in range(MAX_CHART_EVENTS + 2)
    )
    service, _ = build_service(
        securities=(security,), prices=prices, events=raw_events
    )

    chart = service.chart("EXMP", "1y")

    assert chart.total_event_count == MAX_CHART_EVENTS + 2
    assert chart.events_truncated is True
    assert len(chart.events) == MAX_CHART_EVENTS
    assert chart.events[0].id == "event-0002"
    assert chart.events[-1].id == f"event-{MAX_CHART_EVENTS + 1:04d}"


def test_chart_does_not_invent_an_exact_total_after_an_early_scan() -> None:
    security = SecurityMatch(
        ticker="EXMP", company_name="Example", cik="0000000001", exchange="Nasdaq"
    )
    session = date(2026, 7, 10)
    prices = PriceHistoryResult(
        bars=(price_bar(session),),
        source="fixture",
        currency="USD",
    )
    accepted_at = datetime(2026, 7, 10, 12, 0, tzinfo=timezone.utc)
    raw_events = tuple(
        replace(
            event(accepted_at=accepted_at + timedelta(seconds=index)),
            id=f"event-{index:04d}",
        )
        for index in range(MAX_CHART_EVENTS + 2)
    )
    service, _ = build_service(
        securities=(security,),
        prices=prices,
        events=raw_events,
        event_count_exact=False,
    )

    chart = service.chart("EXMP", "1y")

    assert chart.total_event_count is None
    assert chart.events_truncated is True
    assert len(chart.events) == MAX_CHART_EVENTS
