from datetime import datetime, timedelta
from unittest.mock import Mock
from zoneinfo import ZoneInfo

import httpx
import pytest

from scripts import build_ticker_directory as directory


def files(day):
    stamp = day.strftime("File Creation Time: %m%d%Y06:00")
    return {
        "nasdaqlisted.txt": "\n".join([
            directory.HEADERS["nasdaqlisted.txt"],
            "PFBC|Preferred Bank - Common Stock|Q|N|N|100|N|N",
            "GOOG|Alphabet Inc. - Class C Capital Stock|Q|N|N|100|N|N",
            "ARM|Arm Holdings plc - American Depositary Shares|Q|N|N|100|N|N",
            "FAKE|Test Stock|Q|Y|N|100|N|N",
            "TESTW|Test Inc. - Warrants|S|N|N|100|N|N",
            "TESTU|Test Inc. - Units|S|N|N|100|N|N",
            "TESTR|Test Inc. - Rights|S|N|N|100|N|N",
            "TESTP|Test Inc. - Series B Preferred Stock|S|N|N|100|N|N",
            "TESTL|Test Inc. - Senior Notes due 2030|S|N|N|100|N|N",
            stamp + "|||||||",
        ]),
        "otherlisted.txt": "\n".join([
            directory.HEADERS["otherlisted.txt"],
            "REMX|VanEck Rare Earth and Strategic Metals ETF|P|REMX|Y|100|N|REMX",
            "BRK.B|Berkshire Hathaway Inc. New Common Stock|N|BRK.B|N|40|N|BRK.B",
            "SAP|SAP  SE ADS|N|SAP|N|100|N|SAP",
            "BND|Vanguard Total Bond Market ETF|P|BND|Y|100|N|BND",
            "VXX|Short-Term Futures ETN|Z|VXX|Y|100|N|VXX",
            "IPB|6.0518% Index Plus Trust Certificates Series 2003-1|Z|IPB|Y|100|N|IPB",
            "SIXLET|Long Ticker|N|SIXLET|N|100|N|SIXLET",
            "ABC.W|ABC Warrants to purchase Ordinary Shares|N|ABC.W|N|100|N|ABC.W",
            stamp + "||||||",
        ]),
    }


@pytest.fixture
def inputs(monkeypatch):
    monkeypatch.setattr(directory, "MIN_ROWS", dict.fromkeys(directory.HEADERS, 1))
    monkeypatch.setattr(directory, "MIN_LISTINGS", 7)
    return files(datetime.now(ZoneInfo("America/New_York")))


def test_directory_offline_and_downloaded_match(tmp_path, monkeypatch, inputs):
    for name, text in inputs.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    fetch = Mock(side_effect=lambda url, timeout: httpx.Response(
        200, text=inputs[url.removeprefix(directory.BASE)], request=httpx.Request("GET", url),
    ))
    monkeypatch.setattr(httpx, "get", fetch)
    output = tmp_path / "listings.tsv"
    directory.refresh(tmp_path, output)
    fetch.assert_not_called()
    offline = output.read_bytes()
    directory.refresh(output=output)
    assert fetch.call_count == 2
    assert output.read_bytes() == offline
    assert [tuple(line.split("\t")) for line in offline.decode().splitlines()] == [
        ("ARM", "Arm Holdings ADR"), ("BND", "Vanguard Total Bond Market ETF"),
        ("BRK-B", "Berkshire Hathaway Class B"), ("GOOG", "Alphabet Class C"),
        ("PFBC", "Preferred Bank"), ("REMX", "VanEck Rare Earth and Strategic Metals ETF"),
        ("SAP", "SAP SE ADR"),
    ]


@pytest.mark.parametrize("problem", ["header", "missing trailer", "bad row", "duplicate", "different day", "too few"])
def test_rejects_partial_refresh_without_replacing_directory(tmp_path, inputs, problem):
    output = tmp_path / "listings.tsv"
    output.write_bytes(b"previous")
    name = "otherlisted.txt"
    rows = inputs[name].splitlines()
    if problem == "header":
        rows[0] = "Unexpected schema"
    elif problem == "missing trailer":
        rows.pop()
    elif problem == "bad row":
        rows[1] = "truncated|row"
    elif problem == "duplicate":
        rows[1] = rows[1].replace("REMX", "GOOG")
    elif problem == "different day":
        rows[-1] = "File Creation Time: 0101200006:00||||||"
    else:
        rows.pop(1)
    inputs[name] = "\n".join(rows)
    for name, text in inputs.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    with pytest.raises(ValueError):
        directory.refresh(tmp_path, output)
    assert output.read_bytes() == b"previous"


def test_stale_download_fails_before_publication(tmp_path, monkeypatch, inputs):
    stale = files(datetime.now(ZoneInfo("America/New_York")) - timedelta(days=9))
    monkeypatch.setattr(httpx, "get", lambda url, timeout: httpx.Response(
        200, text=stale[url.removeprefix(directory.BASE)], request=httpx.Request("GET", url),
    ))
    with pytest.raises(ValueError, match="Stale"):
        directory.refresh(output=tmp_path / "listings.tsv")
