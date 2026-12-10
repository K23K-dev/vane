"""Read the local Cboe delayed quote-table export (paired call and put columns)."""

from __future__ import annotations

import csv
import io
import re
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

from quantdesk.put_monitor import EASTERN, MAX_ROWS, PutRow, PutSnapshot, _count, _number, _regular_close


MAX_BYTES = 16 * 1024 * 1024
MAX_AGE = timedelta(days=7)


class QuoteCsvError(ValueError):
    pass


def _timestamp(value: str) -> datetime:
    # The timestamp is a quoted field in U.S. exports, e.g.
    # "Date: January 3, 2022, 4:32 PM EST". Never substitute the file mtime.
    value = value.removeprefix("Date:").strip().replace("−", "-")
    match = re.fullmatch(r"(.+?)\s+(EST|EDT|ET|UTC|GMT|(?:UTC|GMT)[+-]\d{1,2}(?::?\d{2})?)", value, re.I)
    message = "Cannot read the quote timestamp. Download the English-language Cboe CSV with its original Date line."
    if not match:
        raise QuoteCsvError(message)
    clock, name = match.groups()
    clock = " ".join(clock.replace(",", " ").replace(" at ", " ").split()).upper()
    name = name.upper()
    for day_format in ("%B %d %Y", "%b %d %Y", "%m/%d/%Y", "%Y-%m-%d"):
        for time_format in ("%I:%M %p", "%I:%M:%S %p", "%H:%M", "%H:%M:%S"):
            try:
                naive = datetime.strptime(clock, f"{day_format} {time_format}")
            except ValueError:
                continue
            if name in {"ET", "EST", "EDT"}:
                stamp = naive.replace(tzinfo=EASTERN)
                if name != "ET" and name != stamp.tzname():
                    raise QuoteCsvError("Cboe quote timestamp has a conflicting Eastern timezone.")
            elif name in {"UTC", "GMT"}:
                stamp = naive.replace(tzinfo=UTC)
            else:
                offset = re.fullmatch(r"(?:UTC|GMT)([+-])(\d{1,2})(?::?(\d{2}))?", name)
                sign, hours, minutes = offset.groups()
                if int(hours) > 23 or int(minutes or 0) > 59:
                    raise QuoteCsvError(message)
                delta = timedelta(hours=int(hours), minutes=int(minutes or 0))
                stamp = naive.replace(tzinfo=timezone(delta if sign == "+" else -delta))
            return stamp.astimezone(UTC)
    raise QuoteCsvError(message)


def _expiry(value: str) -> date:
    for fmt in ("%a %b %d %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    raise QuoteCsvError("The Cboe CSV contains an invalid expiration date.")


def _iv(value: str) -> float | None:
    # Official CSV stores decimal volatility. Honor an explicit percent sign if
    # the spreadsheet was exported with percentage-formatted IV cells.
    parsed = _number(value.removesuffix("%"), positive=True)
    return parsed / 100 if parsed is not None and value.endswith("%") else parsed


def _quotes(text: str, requested: date | None, now: datetime) -> PutSnapshot | None:
    lines = ([field.strip() for field in row] for row in csv.reader(io.StringIO(text), strict=True) if any(row))
    metadata, date_row, header = (next(lines, []) for _ in range(3))
    if not metadata or not re.search(r"\bQQQ\b", metadata[0], re.I):
        raise QuoteCsvError("Select a Cboe quote-table CSV for the Invesco QQQ Trust.")
    last = next((value[5:].strip() for value in metadata if value.startswith("Last:")), "")
    spot = _number(last.replace(",", ""), positive=True)
    if spot is None:
        raise QuoteCsvError("The Cboe CSV is missing its underlying Last price.")
    if not date_row or not date_row[0].startswith("Date:"):
        raise QuoteCsvError("The Cboe CSV is missing its Date line.")
    stamp = _timestamp(date_row[0])
    if stamp > now:
        raise QuoteCsvError("The Cboe CSV quote timestamp is in the future.")
    if now - stamp > MAX_AGE:
        return None

    required = {"Puts", "Bid", "Ask", "IV"}
    if (not header or header[0] != "Expiration Date" or "Calls" not in header
            or "Strike" not in header or "Puts" not in header):
        raise QuoteCsvError("The Cboe CSV needs the original Calls, Strike and Puts column headers.")
    put_start = header.index("Puts")
    put_header = header[put_start:]
    if not required.issubset(put_header) or len(set(put_header)) != len(put_header):
        raise QuoteCsvError("The Cboe CSV is missing or repeating a put quote column.")
    strike_col = header.index("Strike")
    if not header.index("Calls") < strike_col < put_start:
        raise QuoteCsvError("The Cboe CSV quote columns are out of order.")

    by_expiry: dict[date, dict[str, PutRow]] = {}
    for row in lines:
        if len(row) != len(header):
            raise QuoteCsvError("The Cboe CSV contains a row with the wrong number of columns.")
        fields = dict(zip(put_header, row[put_start:]))
        symbol = fields["Puts"]
        match = re.fullmatch(r"QQQ(\d{6})P(\d{8})", symbol)
        if not match:
            continue  # Excludes adjusted contracts and absent sides.
        strike = _number(row[strike_col], positive=True)
        expiry = _expiry(row[0])
        if (strike is None or expiry.strftime("%y%m%d") != match[1]
                or abs(strike - int(match[2]) / 1000) > 1e-8):
            raise QuoteCsvError("A QQQ put symbol disagrees with its expiration or strike.")
        if not 0.8 * spot <= strike <= 1.05 * spot or now >= _regular_close(expiry) + timedelta(minutes=15):
            continue
        bid = _number(fields["Bid"], positive=True)
        ask = _number(fields["Ask"], positive=True)
        if bid is None or ask is None or bid > ask:
            continue
        quotes = by_expiry.setdefault(expiry, {})
        if symbol in quotes:
            raise QuoteCsvError("The Cboe CSV contains duplicate rows for a QQQ put.")
        quotes[symbol] = PutRow(
            symbol=symbol, strike=strike, bid=bid, ask=ask, iv=_iv(fields["IV"]),
            last_price=_number(fields.get("Last Sale"), positive=True),
            volume=_count(fields.get("Volume")), open_interest=_count(fields.get("Open Interest")),
        )
    if not by_expiry:
        return None
    today = now.astimezone(EASTERN).date()
    expirations = sorted(by_expiry)
    selected = requested or min(expirations, key=lambda day: abs((day - today).days - 30))
    if selected not in by_expiry:
        return None
    puts = sorted(by_expiry[selected].values(), key=lambda row: row.strike)
    if len(puts) > MAX_ROWS:
        puts = [puts[round(i * (len(puts) - 1) / (MAX_ROWS - 1))] for i in range(MAX_ROWS)]
    return PutSnapshot(
        source="Cboe CSV", fetched_at=now, spot=spot, spot_as_of=stamp, quote_as_of=stamp,
        quote_date=stamp.astimezone(EASTERN).date(), quote_kind="delayed",
        expirations=expirations, expiry=selected, puts=puts, dte=(selected - today).days,
        quote_dte=max(0.0, (_regular_close(selected).astimezone(UTC) - stamp).total_seconds() / 86400),
    )


def load_csv_puts(path: Path, requested: date | None, now: datetime) -> PutSnapshot | None:
    try:
        with path.open("rb") as stream:
            data = stream.read(MAX_BYTES + 1)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise QuoteCsvError("The local QQQ quote CSV could not be opened.") from exc
    if len(data) > MAX_BYTES:
        raise QuoteCsvError("The QQQ quote CSV exceeds the 16 MB import limit.")
    try:
        return _quotes(data.decode("utf-8-sig"), requested, now)
    except (csv.Error, UnicodeDecodeError) as exc:
        raise QuoteCsvError("Cannot read the Cboe CSV. Use the original UTF-8 export.") from exc
