from __future__ import annotations

from bisect import bisect_left, bisect_right
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from quantdesk.errors import UpstreamDataError
from quantdesk.models import (
    ChartResponse,
    DiscoverResponse,
    InsiderEvent,
    SearchResponse,
)
from quantdesk.prices.base import ChartRange, PriceProvider
from quantdesk.sec.directory import SecurityDirectory
from quantdesk.sec.discovery import DiscoverSide, DiscoveryFeed
from quantdesk.sec.repository import InsiderRepository, RawInsiderEvent

EASTERN = ZoneInfo("America/New_York")
FILING_BOUNDARY_LOOKBACK_DAYS = 10
MAX_CHART_EVENTS = 250


class ChartService:
    def __init__(
        self,
        *,
        directory: SecurityDirectory,
        insiders: InsiderRepository,
        prices: PriceProvider,
        discovery: DiscoveryFeed | None = None,
    ) -> None:
        self.directory = directory
        self.insiders = insiders
        self.prices = prices
        self.discovery_feed = discovery

    def search(self, query: str) -> SearchResponse:
        return SearchResponse(
            query=query,
            results=self.directory.search(query),
            fetched_at=datetime.now(timezone.utc),
        )

    def discover(
        self, *, side: DiscoverSide = "both", limit: int = 20
    ) -> DiscoverResponse:
        if self.discovery_feed is None:
            raise UpstreamDataError("The Discover feed is not configured")
        return self.discovery_feed.discover(side=side, limit=limit)

    def chart(self, ticker: str, chart_range: ChartRange) -> ChartResponse:
        security = self.directory.resolve(ticker)
        price_result = self.prices.history(security.ticker, chart_range)
        session_dates = [bar.date for bar in price_result.bars]
        marker_session_dates = sorted(
            {
                *(bar.date for bar in price_result.context_bars),
                *session_dates,
            }
        )
        range_start = (
            session_dates[0]
            if session_dates
            else self._fallback_start_date(chart_range)
        )
        filing_start = (
            range_start - timedelta(days=FILING_BOUNDARY_LOOKBACK_DAYS)
            if range_start is not None
            else None
        )

        warnings = list(price_result.warnings)
        raw_events: tuple[RawInsiderEvent, ...] = ()
        event_count_exact = True
        overlay_suppressed = False
        cik_securities = self.directory.tickers_for_cik(security.cik)
        if len(cik_securities) > 1:
            overlay_suppressed = True
            mapped_tickers = ", ".join(item.ticker for item in cik_securities)
            warnings.append(
                "Insider overlays are hidden because SEC filings for this issuer "
                f"cannot be attributed safely between share classes ({mapped_tickers})."
            )
        else:
            filing_result = self.insiders.events_for_cik(
                security.cik,
                start_date=filing_start,
                event_limit=MAX_CHART_EVENTS,
            )
            raw_events = filing_result.events
            event_count_exact = filing_result.event_count_exact
            warnings.extend(filing_result.warnings)

        events: list[InsiderEvent] = []
        for raw_event in raw_events:
            marker_date, exact_session = self._marker_date(
                raw_event, marker_session_dates
            )
            if session_dates and marker_date < session_dates[0]:
                continue
            future_public = bool(session_dates and marker_date > session_dates[-1])
            if future_public:
                warnings.append(
                    "A newly filed event is public after the latest price bar and "
                    "is waiting for its first market session."
                )
            elif not exact_session and marker_date not in session_dates:
                warnings.append(
                    "A newly filed event is waiting for the next available market "
                    "session."
                )
            events.append(self._api_event(raw_event, marker_date))
        events.sort(
            key=lambda event: (
                event.marker_date,
                event.accepted_at or datetime.min.replace(tzinfo=timezone.utc),
                event.id,
            )
        )
        total_event_count = len(events) if event_count_exact else None
        events_truncated = not event_count_exact or len(events) > MAX_CHART_EVENTS
        if events_truncated:
            events = events[-MAX_CHART_EVENTS:]

        if not events and not overlay_suppressed:
            warnings.append(
                "No SEC Form 4 purchase or sale transactions were found for "
                f"{security.ticker} in this range."
            )
        if "set SEC_USER_AGENT" in getattr(
            getattr(self.directory, "client", None), "user_agent", ""
        ):
            warnings.append(
                "Set SEC_USER_AGENT to an identifiable application name and "
                "contact before shared use."
            )

        return ChartResponse(
            ticker=security.ticker,
            company_name=security.company_name,
            cik=security.cik,
            exchange=security.exchange,
            currency=price_result.currency,
            as_of=session_dates[-1] if session_dates else None,
            fetched_at=datetime.now(timezone.utc),
            sources={
                "prices": price_result.source,
                "insiders": "U.S. SEC EDGAR Form 4 and Form 4/A ownership filings",
            },
            warnings=list(dict.fromkeys(warnings)),
            prices=list(price_result.bars),
            events=events,
            total_event_count=total_event_count,
            events_truncated=events_truncated,
        )

    @staticmethod
    def _marker_date(
        event: RawInsiderEvent, session_dates: list[date]
    ) -> tuple[date, bool]:
        """Map public availability to the first session where the event was usable.

        Acceptance timestamps are authoritative when present. An acceptance at or after
        the 4 p.m. New York close moves to the following price session. If the SEC only
        supplies a filing date, the following session is used conservatively.
        """

        if event.accepted_at is not None:
            accepted_eastern = event.accepted_at.astimezone(EASTERN)
            public_date = accepted_eastern.date()
            after_close = accepted_eastern.time() >= time(16, 0)
            insertion = (
                bisect_right(session_dates, public_date)
                if after_close
                else bisect_left(session_dates, public_date)
            )
        else:
            public_date = event.filing_date
            after_close = True
            insertion = bisect_right(session_dates, public_date)

        if insertion < len(session_dates):
            return session_dates[insertion], True

        # A filing after the latest downloaded bar has no realized session yet. Do not
        # move it backward. Use the next weekday as a display placeholder and flag it.
        candidate = public_date + timedelta(days=1 if after_close else 0)
        while candidate.weekday() >= 5:
            candidate += timedelta(days=1)
        return candidate, False

    @staticmethod
    def _api_event(event: RawInsiderEvent, marker_date: date) -> InsiderEvent:
        return InsiderEvent(
            id=event.id,
            accession_number=event.accession_number,
            filing_url=event.filing_url,
            form=event.form,
            code=event.code,  # type: ignore[arg-type]
            side="purchase" if event.code == "P" else "sale",
            transaction_date=event.transaction_date,
            filing_date=event.filing_date,
            accepted_at=event.accepted_at,
            marker_date=marker_date,
            insider_name=event.insider_name,
            owner_keys=list(event.owner_key),
            role=event.role,
            security_title=event.security_title,
            shares=ChartService._float(event.shares),
            price=ChartService._float(event.price),
            value=ChartService._float(event.value),
            post_transaction_shares=ChartService._float(event.post_transaction_shares),
            ownership=event.ownership,
            nature_of_ownership=event.nature_of_ownership,
            derivative=event.derivative,
        )

    @staticmethod
    def _float(value: Decimal | None) -> float | None:
        return float(value) if value is not None else None

    @staticmethod
    def _fallback_start_date(chart_range: ChartRange) -> date | None:
        if chart_range == "max":
            return None
        years = {"1y": 1, "3y": 3, "5y": 5}[chart_range]
        today = date.today()
        try:
            return today.replace(year=today.year - years)
        except ValueError:
            return today.replace(month=2, day=28, year=today.year - years)
