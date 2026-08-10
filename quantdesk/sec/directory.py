from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Any

from quantdesk.errors import SecurityNotFoundError, UpstreamDataError
from quantdesk.models import SecurityMatch
from quantdesk.sec.client import SecClient

COMPANY_TICKERS_URL = "https://www.sec.gov/files/company_tickers_exchange.json"


class SecurityDirectory:
    def __init__(self, client: SecClient, *, cache_seconds: int = 86_400) -> None:
        self.client = client
        self.cache_seconds = cache_seconds
        self._securities: tuple[SecurityMatch, ...] | None = None
        self._by_ticker: dict[str, SecurityMatch] = {}
        self._by_cik: dict[str, tuple[SecurityMatch, ...]] = {}
        self._lock = threading.Lock()

    def all(self) -> tuple[SecurityMatch, ...]:
        if self._securities is not None:
            return self._securities
        with self._lock:
            if self._securities is None:
                payload = self.client.get_json(
                    COMPANY_TICKERS_URL,
                    namespace="sec-directory",
                    max_age_seconds=self.cache_seconds,
                )
                self._securities = self._parse(payload)
                self._by_ticker = {
                    security.ticker.upper(): security for security in self._securities
                }
                by_cik: dict[str, dict[str, SecurityMatch]] = {}
                for security in self._securities:
                    by_cik.setdefault(security.cik, {})[security.ticker.upper()] = (
                        security
                    )
                self._by_cik = {
                    cik: tuple(sorted(matches.values(), key=lambda item: item.ticker))
                    for cik, matches in by_cik.items()
                }
        return self._securities

    @staticmethod
    def _parse(payload: Any) -> tuple[SecurityMatch, ...]:
        if not isinstance(payload, dict):
            raise UpstreamDataError("SEC ticker mapping was not a JSON object")
        fields = payload.get("fields")
        rows = payload.get("data")
        if not isinstance(fields, list) or not isinstance(rows, list):
            raise UpstreamDataError("SEC ticker mapping has an unexpected schema")
        positions = {str(name): index for index, name in enumerate(fields)}
        required = {"cik", "name", "ticker"}
        if not required.issubset(positions):
            raise UpstreamDataError("SEC ticker mapping is missing required columns")

        securities: list[SecurityMatch] = []
        for row in rows:
            if not isinstance(row, list):
                continue
            try:
                ticker = str(row[positions["ticker"]]).strip().upper()
                company_name = str(row[positions["name"]]).strip()
                cik = str(row[positions["cik"]]).strip().zfill(10)
                exchange_position = positions.get("exchange")
                exchange_value = (
                    str(row[exchange_position]).strip()
                    if exchange_position is not None
                    and exchange_position < len(row)
                    and row[exchange_position] is not None
                    else ""
                )
            except (IndexError, TypeError):
                continue
            if ticker and company_name and cik.isdigit():
                securities.append(
                    SecurityMatch(
                        ticker=ticker,
                        company_name=company_name,
                        cik=cik,
                        exchange=exchange_value or None,
                    )
                )
        if not securities:
            raise UpstreamDataError("SEC ticker mapping contained no usable securities")
        return tuple(securities)

    def resolve(self, ticker: str) -> SecurityMatch:
        normalized = ticker.strip().upper()
        self.all()
        security = self._by_ticker.get(normalized)
        if security is None:
            raise SecurityNotFoundError(
                f"Ticker {normalized or ticker!r} was not found in the SEC "
                "company mapping"
            )
        return security

    def tickers_for_cik(self, cik: str) -> tuple[SecurityMatch, ...]:
        """Return every current ticker mapped to an issuer CIK by the SEC."""

        self.all()
        try:
            normalized = str(int(cik)).zfill(10)
        except (TypeError, ValueError):
            normalized = str(cik).strip().zfill(10)
        return self._by_cik.get(normalized, ())

    def search(self, query: str, *, limit: int = 12) -> list[SecurityMatch]:
        normalized = " ".join(query.upper().split())
        if not normalized:
            return []

        def rank(security: SecurityMatch) -> tuple[int, int, int, str]:
            ticker = security.ticker.upper()
            name = security.company_name.upper()
            if ticker == normalized:
                bucket = 0
            elif ticker.startswith(normalized):
                bucket = 1
            elif normalized in ticker:
                bucket = 2
            elif name.startswith(normalized):
                bucket = 3
            elif any(word.startswith(normalized) for word in name.split()):
                bucket = 4
            else:
                bucket = 5
            major_exchanges = {"NASDAQ", "NYSE", "NYSE AMERICAN"}
            exchange_priority = (
                0 if (security.exchange or "").upper() in major_exchanges else 1
            )
            return bucket, exchange_priority, len(ticker), ticker

        matches = [
            security
            for security in self.all()
            if normalized in security.ticker.upper()
            or normalized in security.company_name.upper()
        ]
        matches.sort(key=rank)
        return matches[:limit]

    @staticmethod
    def fetched_at() -> datetime:
        return datetime.now(timezone.utc)
