import os
import time
from datetime import date, datetime
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import httpx
import pytest

from backend.cache import DiskCache
from backend.market.finra import MARGIN_XLSX, MAX_BYTES
from backend.market.indicators import EASTERN, MARGIN_DEBT, MarketService, _indicator


def workbook(*rows, header="Debit Balances in Customers' Securities Margin Accounts"):
    out = BytesIO()
    data = [f'<row r="1"><c r="A1"><is><t>Year-Month</t></is></c><c r="B1"><is><t>{header}</t></is></c></row>']
    for i, (month, amount) in enumerate(rows, 2):
        debit = f'<c r="B{i}"><v>{amount}</v></c>' if amount is not None else ""
        data.append(f'<row r="{i}"><c r="A{i}" t="inlineStr"><is><t>{month}</t></is></c>'
                    f'{debit}<c r="C{i}"><v>550000</v></c></row>')
    with ZipFile(out, "w", ZIP_DEFLATED) as archive:
        archive.writestr("xl/worksheets/sheet1.xml", '<worksheet xmlns="http://schemas.openxmlformats.org/'
                         'spreadsheetml/2006/main"><sheetData>' + "".join(data) + "</sheetData></worksheet>")
    return out.getvalue()


def test_finra_month_end_balances_are_dollars_and_exclude_credit_columns(tmp_path):
    service = MarketService(DiskCache(tmp_path))
    now = datetime(2026, 12, 12, 12, tzinfo=EASTERN)
    payload = workbook(("2026-12", 999999), ("2026-11", 1360714), ("2026-10", 1448360),
                       ("2026-09", None), ("2026-08", "nan"), ("2026-07", -1),
                       ("2026-13", 12345), ("2024-02", 100000))
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, content=payload))) as client:
        rows, warning = service._series(MARGIN_DEBT, client, now)
    assert warning is None
    assert rows == [(date(2024, 2, 29), 100_000_000_000),
                    (date(2026, 10, 31), 1_448_360_000_000),
                    (date(2026, 11, 30), 1_360_714_000_000)]
    series = _indicator(MARGIN_DEBT, rows)
    assert series.unit == "usd" and series.source == "FINRA"
    assert series.change == -87_646_000_000 and series.change_pct == -6.0514
    gap = _indicator(MARGIN_DEBT, rows[:-1])
    assert gap.change is gap.change_pct is None


@pytest.mark.parametrize("payload", [
    b"<html>Offline</html>", workbook(("2026-11", 1), header="Free Credit Balances"),
    workbook(("2026-11", 1), header="z" * MAX_BYTES), b"x" * (MAX_BYTES + 1),
], ids=["html", "changed-columns", "oversize-xml", "oversize-download"])
def test_bad_finra_workbook_isolated_from_other_feeds(tmp_path, payload):
    service = MarketService(DiskCache(tmp_path))
    now = datetime(2026, 12, 12, 12, tzinfo=EASTERN)
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, content=payload))) as client:
        rows, warning = service._series(MARGIN_DEBT, client, now)
    assert rows == [] and warning == "Margin debt: data unavailable from FINRA."


def test_finra_keeps_completed_month_and_history_during_bad_or_partial_refreshes(tmp_path):
    cache = DiskCache(tmp_path)
    calls = []
    payload = workbook(("2026-11", 1100), ("2026-10", 1000))

    def respond(request):
        assert str(request.url) == MARGIN_XLSX
        calls.append(request.url)
        return httpx.Response(200, content=payload)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        def fetch(year, month):
            now = datetime(year, month, 19, 12, tzinfo=EASTERN)
            return MarketService(cache)._series(MARGIN_DEBT, client, now)

        rows, warning = fetch(2026, 12)
        assert warning is None
        file = next((tmp_path / "market").glob("*.cache"))
        aged = time.time() - 14 * 86400
        os.utime(file, (aged, aged))
        assert fetch(2026, 12) == (rows, None) and len(calls) == 1
        payload = b"Offline"
        fallback, warning = fetch(2027, 1)
        assert fallback == rows and "saved" in warning
        payload = workbook(("2026-12", 1200))
        assert fetch(2027, 1) == ([*rows, (date(2026, 12, 31), 1_200_000_000)], None)
