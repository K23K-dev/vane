from __future__ import annotations

import pytest

from quantdesk.errors import SecurityNotFoundError, UpstreamDataError
from quantdesk.sec.directory import SecurityDirectory


class StubSecClient:
    user_agent = "test"

    def __init__(self, payload):
        self.payload = payload
        self.calls = 0

    def get_json(self, *args, **kwargs):
        self.calls += 1
        return self.payload


def ticker_payload():
    return {
        "fields": ["cik", "name", "ticker", "exchange"],
        "data": [
            [999999, "Apple iSports Group, Inc.", "AAPI", "OTC"],
            [320193, "Apple Inc.", "AAPL", "Nasdaq"],
            [1652044, "Alphabet Inc.", "GOOGL", "Nasdaq"],
            [1652044, "Alphabet Inc.", "GOOG", "Nasdaq"],
            [1018724, "Amazon.com, Inc.", "AMZN", "Nasdaq"],
            [789019, "Microsoft Corp", "MSFT", "Nasdaq"],
        ],
    }


def test_mapping_resolves_padded_cik_and_loads_once() -> None:
    client = StubSecClient(ticker_payload())
    directory = SecurityDirectory(client)

    apple = directory.resolve(" aapl ")

    assert apple.company_name == "Apple Inc."
    assert apple.cik == "0000320193"
    assert apple.exchange == "Nasdaq"
    assert directory.resolve("AAPL") == apple
    assert client.calls == 1


def test_search_prioritizes_exact_ticker_then_company_matches() -> None:
    directory = SecurityDirectory(StubSecClient(ticker_payload()))

    assert [item.ticker for item in directory.search("AAPL")] == ["AAPL"]
    assert directory.search("Apple")[0].ticker == "AAPL"
    assert directory.search("micro")[0].ticker == "MSFT"


def test_unknown_ticker_has_explicit_error() -> None:
    directory = SecurityDirectory(StubSecClient(ticker_payload()))

    with pytest.raises(SecurityNotFoundError, match="NOPE"):
        directory.resolve("NOPE")


def test_directory_exposes_every_ticker_for_a_multi_class_cik() -> None:
    directory = SecurityDirectory(StubSecClient(ticker_payload()))

    assert [item.ticker for item in directory.tickers_for_cik("1652044")] == [
        "GOOG",
        "GOOGL",
    ]


def test_rejects_unexpected_mapping_schema() -> None:
    directory = SecurityDirectory(StubSecClient({"unexpected": []}))

    with pytest.raises(UpstreamDataError, match="schema"):
        directory.all()
