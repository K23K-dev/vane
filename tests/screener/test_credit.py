"""Parent credit disclosures with synthetic grades and offline issuer pages."""
from copy import deepcopy
from datetime import datetime, timedelta
from unittest.mock import Mock

import httpx
import pytest

from backend.cache import DiskCache
from backend.market.sessions import EASTERN
from backend.screener import credit

NOW = datetime(2026, 12, 28, 23, 45, tzinfo=EASTERN)
JPM = "JPMORGAN CHASE & CO"
BAC = "BANK OF AMERICA CORP MTN"
HSBC = "HSBC HOLDINGS PLC"


def table(*rows):
    return "<table>" + "".join(
        "<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows
    ) + "</table>"


def american_page(issuer=JPM, grades=("Baa3", "BB+", "A−")):
    """Use different values for each agency to detect transposition."""
    jpm = issuer == JPM
    return ("<p>JPMorgan Chase &amp; Co.</p>" if jpm else "<h3>Bank of America Corporation</h3>") + table(
        ["Type", "Moody’s", "S&amp;P" if jpm else "Standard &amp; Poor’s", "Fitch"],
        ["Outlook", "Negative", "Positive", "Stable"],
        ["Long-term issuer rating" if jpm else "Long-term senior", *grades],
        ["Short-term issuer rating" if jpm else "Short-term", "P-3", "A-2", "F1+"],
        ["Subordinated", "Ba3", "B", "B+"],
    )


def hsbc_page():
    return table(
        ["HSBC Holdings plc"], ["", "", "Rating", "Outlook"],
        ["Fitch", "Long Term / Senior", "BB+", "Negative"], ["Short Term", "F3", "-"],
        ["Moody’s", "Long Term / Senior", "Ba2", "Stable"], ["Short Term", "NP", "-"],
        ["Standard and Poor’s", "Long Term / Senior", "AA−", "Developing"], ["Short Term", "A-1+", "-"],
    )


@pytest.mark.parametrize("name,basis", [(JPM, "JPMorgan · issuer"), (BAC, "BofA · senior")])
def test_us_tables_map_agencies_and_ignore_other_entities_and_subordinated_rows(name, basis):
    other = american_page(name, ("Aaa", "AAA", "AAA")).replace("Co.", "Bank").replace("Corporation", "N.A.")
    result = credit.parse_credit(name, other + american_page(name))
    assert result == {
        "B043": "BBB-", "B044": "Investment grade", "B935": basis,
        "B047": "A-", "B048": "Stable", "B049": "F1+",
        "B050": "Baa3", "B051": "Negative", "B052": "P-3",
        "B053": "BB+", "B054": "Positive", "B055": "A-2",
    }
    assert all(key in credit.FIELDS for key in result)
    assert credit.FIELDS["B934"][0] == "date"


def test_hsbc_agencies_use_paired_rows_and_median_crosses_speculative_boundary():
    result = credit.parse_credit(HSBC, hsbc_page())
    assert result == {
        "B043": "BB+", "B044": "Speculative grade", "B935": "HSBC · long term / senior",
        "B047": "BB+", "B048": "Negative", "B049": "F3",
        "B050": "Ba2", "B051": "Stable", "B052": "NP",
        "B053": "AA-", "B054": "Developing", "B055": "A-1+",
    }


@pytest.mark.parametrize("name,html", [
    (JPM, "<p>Unavailable</p>"),
    (JPM, american_page().replace("Chase &amp; Co.", "Chase Bank, N.A.")),
    (BAC, american_page(BAC).replace("Bank of America Corporation", "BofA Finance LLC")),
    (BAC, american_page(BAC).replace("Long-term senior", "Long-term subordinated")),
    (JPM, american_page().replace("S&amp;P", "Fitch")),
    (JPM, american_page().replace("<td>P-3</td>", "")),
    (HSBC, hsbc_page().replace("HSBC Holdings plc", "HSBC UK Bank plc")),
    (HSBC, hsbc_page().replace("Standard and Poor’s", "Other")),
    (HSBC, hsbc_page().replace("Short Term", "Long Term")),
    (HSBC, hsbc_page().replace("<td>Developing</td>", "")),
    (HSBC, hsbc_page().replace("Outlook", "Date")),
])
def test_unreviewed_headings_or_unexpected_tables_are_rejected(name, html):
    assert credit.parse_credit(name, html) == {}


@pytest.mark.parametrize("missing", ["", "N/A", "WR", "D", "Ca", "(P) A1", "Baa3 (1)"])
def test_missing_or_ineligible_long_grade_blocks_outlook_and_composite(missing):
    result = credit.parse_credit(JPM, american_page(grades=(missing, "BB+", "BBB-")))
    assert {"B043", "B044", "B050", "B051"}.isdisjoint(result)
    assert result["B052"] == "P-3" and result["B053"] == "BB+"
    assert credit.parse_credit(JPM, american_page(grades=("WR", "NR", "D"))) == {}


def test_unknown_outlook_and_wrong_agency_short_grade_do_not_erase_valid_long_ratings():
    page = american_page().replace("Positive", "On watch").replace("F1+", "P-1")
    result = credit.parse_credit(JPM, page)
    assert "B054" not in result and "B049" not in result
    assert result["B047"] == "A-" and result["B043"] == "BBB-"


def snapshot(*names):
    return {
        "asset": "bond", "scope": "LQD", "as_of": "2026-12-24", "warnings": [], "partial": False,
        "rows": [{"name": name, "symbol": f"L{i:08}", "metrics": {"B920": "2026-12-24", "B082": 3.25}}
                 for i, name in enumerate(names)],
    }


@pytest.fixture
def offline(monkeypatch, tmp_path):
    provider = Mock()
    with httpx.Client(transport=httpx.MockTransport(provider)) as client:
        monkeypatch.setattr(credit.market_client, "get", lambda: client)
        yield DiskCache(tmp_path), provider


def test_unreviewed_similar_names_never_trigger_an_issuer_request(offline):
    cache, provider = offline
    original = snapshot(JPM + " MTN", "BANK OF AMERICA CORP", "HSBC BANK PLC", HSBC.lower())
    assert credit.add_credit(original, cache, NOW, True) == original
    provider.assert_not_called()


def test_one_request_per_matching_parent_and_no_changes_to_input_or_holding_date(offline):
    cache, provider = offline
    source = snapshot(JPM, HSBC, "OTHER", HSBC, BAC)
    original = deepcopy(source)
    pages = {JPM: american_page(), BAC: american_page(BAC), HSBC: hsbc_page().replace("−", "-")}
    urls = {credit.SOURCES[name][1]: page.encode("cp1252" if name == HSBC else "utf8")
            for name, page in pages.items()}
    provider.side_effect = lambda request: httpx.Response(200, content=urls[str(request.url)])
    result = credit.add_credit(source, cache, NOW, False)
    assert source == original and result["as_of"] == "2026-12-24"
    assert provider.call_count == len(urls) and not result["partial"]
    assert {str(call.args[0].url) for call in provider.call_args_list} == set(urls)
    for before, after in zip(original["rows"], result["rows"], strict=True):
        assert before["symbol"] == after["symbol"]
        if before["name"] == "OTHER":
            assert after == before
            continue
        metrics = after["metrics"]
        assert metrics["B934"] == "2026-12-28" and metrics["B920"] == "2026-12-24"
        assert metrics["B082"] == 3.25
        assert metrics["B043"] == ("BB+" if before["name"] == HSBC else "BBB-")
        assert {"B045", "B046", "B056", "B057", "B058"}.isdisjoint(metrics)


def test_cached_retrieval_date_is_preserved_until_successful_refresh(offline):
    cache, provider = offline
    tomorrow = NOW + timedelta(minutes=30)
    provider.side_effect = [httpx.Response(200, text=american_page()), httpx.Response(503),
                            httpx.Response(200, text=american_page(grades=("Aa1", "AAA", "A")))]
    first = credit._get(cache, JPM, NOW, False)
    assert first["B934"] == "2026-12-28"
    assert credit._get(cache, JPM, tomorrow, False) == first
    assert provider.call_count == 1
    assert not credit._get(cache, JPM, tomorrow, True)
    assert credit._get(cache, JPM, tomorrow, False) == first
    updated = credit._get(cache, JPM, tomorrow, True)
    assert updated["B934"] == "2026-12-29" and updated["B043"] == "AA+"
    assert provider.call_count == 3


@pytest.mark.parametrize("failure", [httpx.Response(403), httpx.Response(200, text="<html/>"),
                                     httpx.ReadTimeout("offline")])
def test_disclosure_failure_does_not_poison_cache_or_discard_other_rows(offline, failure):
    cache, provider = offline
    source = snapshot(HSBC, JPM)
    source["warnings"].append("Existing holdings warning")

    def respond(request):
        if str(request.url) == credit.SOURCES[HSBC][1]:
            if isinstance(failure, Exception):
                raise failure
            return failure
        return httpx.Response(200, text=american_page())

    provider.side_effect = respond
    result = credit.add_credit(source, cache, NOW, False)
    assert result["partial"] and result["warnings"][:-1] == source["warnings"]
    assert result["rows"][0] == source["rows"][0]
    assert result["rows"][1]["metrics"]["B043"] == "BBB-"
    provider.side_effect = [httpx.Response(200, text=hsbc_page())]
    recovered = credit.add_credit(source, cache, NOW, False)
    assert recovered["rows"][0]["metrics"]["B043"] == "BB+"
    assert provider.call_count == 3
