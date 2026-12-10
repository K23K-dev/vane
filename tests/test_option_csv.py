from datetime import UTC, date, datetime, timedelta

import pytest

from quantdesk import option_csv


NOW = datetime(2026, 12, 10, 7, 0, tzinfo=UTC)
HEADER = "Expiration Date,Calls,Last Sale,Net,Bid,Ask,Volume,IV,Delta,Gamma,Open Interest,Strike,Puts,Last Sale,Net,Bid,Ask,Volume,IV,Delta,Gamma,Open Interest"


def export(tmp_path, *, rows=None, timestamp="December 9, 2026, 4:32 PM EST"):
    # Distinct values for the two sides guard against dict readers silently
    # assigning the duplicated quote fields from the wrong option.
    rows = rows if rows is not None else [
        "Fri Jan 08 2027,QQQ270108C00621000,38,1,37.90,38.30,114,0.19,0.8,0.01,221,621.00,QQQ270108P00621000,11,0.2,10.75,11.15,93,0.3133,-0.3,0.01,60",
        "Fri Jan 15 2027,QQQ270115C00620000,41,1,40,41,80,0.20,0.8,0.02,230,620,QQQ270115P00620000,12,0.1,11.80,12.10,94,29.50%,-0.3,0.01,61",
    ]
    path = tmp_path / "qqq-quotes.csv"
    path.write_text("\n".join([
        '"Invesco QQQ Trust, Series 1",Last: 653.69,Change: 1.23',
        f'"Date: {timestamp}",Bid: 653.68,Ask: 653.70,Size: 1*1,"Volume: 23,023,221"',
        HEADER, *rows,
    ]), encoding="utf-8-sig")
    return path


def test_reads_qqq_put_columns_and_embedded_snapshot_time(tmp_path):
    path = export(tmp_path)
    data = option_csv.load_csv_puts(path, None, NOW)
    assert data.expirations == [date(2027, 1, 8), date(2027, 1, 15)]
    assert data.expiry == date(2027, 1, 8)
    assert data.quote_kind == "delayed"
    assert data.spot == 653.69
    assert data.quote_as_of == data.spot_as_of == datetime(2026, 12, 9, 21, 32, tzinfo=UTC)
    assert data.quote_date == date(2026, 12, 9)
    row, = data.puts
    assert (row.strike, row.bid, row.ask, row.iv) == (621, 10.75, 11.15, .3133)
    assert (row.volume, row.open_interest, row.last_trade_at) == (93, 60, None)
    selected = option_csv.load_csv_puts(path, date(2027, 1, 15), NOW)
    assert selected.puts[0].iv == pytest.approx(.295)


def test_missing_old_and_absent_expiry_fall_through(tmp_path):
    assert option_csv.load_csv_puts(tmp_path / "absent.csv", None, NOW) is None
    path = export(tmp_path)
    assert option_csv.load_csv_puts(path, date(2027, 1, 22), NOW) is None
    assert option_csv.load_csv_puts(path, None, NOW + timedelta(days=8)) is None


def test_dst_and_bad_timestamp(tmp_path):
    assert option_csv._timestamp("Date: June 3, 2026 at 4:30 PM EDT") == datetime(2026, 6, 3, 20, 30, tzinfo=UTC)
    for stamp in ("June 3, 2026 at 4:30 PM EST", "not a timestamp", "December 11, 2026, 4:32 PM EST"):
        with pytest.raises(option_csv.QuoteCsvError):
            option_csv.load_csv_puts(export(tmp_path, timestamp=stamp), None, NOW)


def test_rejects_mismatched_symbol_and_wrong_underlying(tmp_path):
    path = export(tmp_path)
    original = path.read_text(encoding="utf-8-sig")
    path.write_text(original.replace("QQQ270108P00621000", "QQQ270108P00620000"), encoding="utf-8")
    with pytest.raises(option_csv.QuoteCsvError, match="disagrees"):
        option_csv.load_csv_puts(path, None, NOW)
    path.write_text(original.replace("Invesco QQQ Trust", "SPDR S&P 500"), encoding="utf-8")
    with pytest.raises(option_csv.QuoteCsvError, match="QQQ Trust"):
        option_csv.load_csv_puts(path, None, NOW)


def test_ignores_adjusted_roots_and_crossed_books(tmp_path):
    path = export(tmp_path)
    raw = path.read_text(encoding="utf-8-sig").replace("QQQ270108P00621000", "QQQ1270108P00621000")
    path.write_text(raw.replace("11.80,12.10", "12.80,12.10"), encoding="utf-8")
    assert option_csv.load_csv_puts(path, None, NOW) is None


def test_size_is_bounded(tmp_path, monkeypatch):
    path = export(tmp_path)
    monkeypatch.setattr(option_csv, "MAX_BYTES", 50)
    with pytest.raises(option_csv.QuoteCsvError, match="import limit"):
        option_csv.load_csv_puts(path, None, NOW)
