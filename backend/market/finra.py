"""Monthly customer margin debit balances from FINRA's public workbook."""

from __future__ import annotations

import math
from calendar import monthrange
from datetime import date
from io import BytesIO
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile
from zlib import error as ZlibError

import httpx

MARGIN_XLSX = "https://www.finra.org/sites/default/files/2021-03/margin-statistics.xlsx"
MAX_BYTES = 1024 * 1024  # Published workbook ~20 KB, uncompressed worksheet ~67 KB.


def _worksheet(client: httpx.Client) -> ElementTree.Element:
    workbook = BytesIO()
    with client.stream("GET", MARGIN_XLSX) as response:
        response.raise_for_status()
        for block in response.iter_bytes(chunk_size=65536):
            if workbook.tell() + len(block) > MAX_BYTES:
                raise ValueError("Oversize FINRA workbook")
            workbook.write(block)

    # Read only the one known worksheet, limiting its expanded size independently.
    try:
        with ZipFile(workbook) as archive, archive.open("xl/worksheets/sheet1.xml") as sheet:
            xml = sheet.read(MAX_BYTES + 1)
        if len(xml) > MAX_BYTES or b"<!DOCTYPE" in xml:
            raise ValueError("Unexpected FINRA worksheet")
        return ElementTree.fromstring(xml)
    except (BadZipFile, ZlibError, EOFError, RuntimeError, LookupError, ElementTree.ParseError) as exc:
        raise ValueError("Invalid FINRA workbook") from exc


def margin_debt(client: httpx.Client, today: date) -> list[tuple[date, float]]:
    rows = _worksheet(client).iterfind("{*}sheetData/{*}row")
    header = next(rows, None)
    if (header is None or header.findtext("{*}c[@r='A1']/{*}is/{*}t") != "Year-Month"
            or header.findtext("{*}c[@r='B1']/{*}is/{*}t") != "Debit Balances in Customers' Securities Margin Accounts"):
        raise ValueError("Missing FINRA margin debt column")

    balances = {}
    for row in rows:
        # Use explicit cell addresses. A blank debit must never shift free credits into its place.
        cells = {cell.get("r", "").rstrip("0123456789"): cell for cell in row.iterfind("{*}c")}
        if "A" not in cells or "B" not in cells or cells["B"].get("t", "n") != "n":
            continue
        month = cells["A"].findtext("{*}is/{*}t")
        raw = cells["B"].findtext("{*}v")
        if not month or not raw:
            continue
        try:
            first = date.fromisoformat(f"{month}-01")
            amount = float(raw) * 1_000_000  # FINRA reports balances in millions of USD.
        except ValueError:
            continue
        day = first.replace(day=monthrange(first.year, first.month)[1])
        if day <= today and math.isfinite(amount) and amount > 0:
            balances[day] = amount
    return sorted(balances.items())
