"""Read issuer slices of a free SEC Company Facts archive, without fetching the entire file."""

from __future__ import annotations

import io
import logging
from pathlib import Path

import httpx

from quantdesk import USER_AGENT
from quantdesk.cache import DiskCache
from quantdesk.screener.filings import parse_filings

# The size and offsets identify this immutable Parquet release only.
REVISION = "e4088db1b10363c29719508935991a851587d17c"
URL = f"https://huggingface.co/datasets/DenyTranDFW/edgar_xbrl_companyfacts/resolve/{REVISION}/Facts_UsGaap.parquet"
SIZE = 1_498_113_812
FOOTER = 1_460_286_536
_NAMESPACE = "screener-sec-" + REVISION[:10]
_COLUMNS = ["form", "filed", "fy", "fp", "start", "end", "accn", "item", "unit_type", "val_text"]
_PANEL = _NAMESPACE + "-panel-v2"
log = logging.getLogger(__name__)


class _RowGroup(io.RawIOBase):
    """Provide absolute Parquet offsets into one compressed row group."""

    def __init__(self, start: int, block: bytes):
        self.start, self.block, self.position = start, block, 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        self.position = (0, self.position, SIZE)[whence] + offset
        return self.position

    def read(self, size=-1):
        pos = self.position - self.start
        if pos < 0 or size < 0 or pos + size > len(self.block):
            raise ValueError("Read outside issuer block")
        self.position += size
        return self.block[pos:pos+size]


class Archive:
    def __init__(self, root: Path):
        self.cache = DiskCache(root)
        self.client = httpx.Client(follow_redirects=True, timeout=25, headers={
            "User-Agent": f"{USER_AGENT} (https://github.com/K23K-dev/vane)",
        })

    def __enter__(self):
        try:
            import pyarrow.parquet as pq

            self.meta = pq.read_metadata(io.BytesIO(b"PAR1" + self.block(FOOTER, SIZE)))
            self.index = {}
            for i in range(self.meta.num_row_groups):
                group = self.meta.row_group(i)
                last = group.column(self.meta.num_columns - 1)
                name = last.statistics.min
                if name and name == last.statistics.max and name.startswith("CIK") and name[3:13].isdigit():
                    start = group.column(0).dictionary_page_offset
                    end = last.dictionary_page_offset + last.total_compressed_size
                    self.index[int(name[3:13])] = (i, start, end)
            return self
        except Exception:
            self.client.close()
            raise

    def __exit__(self, *args):
        self.client.close()

    def block(self, start: int, stop: int) -> bytes:
        key = f"{start}-{stop}"
        data = self.cache.get_bytes(_NAMESPACE, key, max_age_seconds=None)
        if data and len(data) == stop - start:
            return data
        with self.client.stream("GET", URL, headers={"Range": f"bytes={start}-{stop-1}"}) as response:
            response.raise_for_status()
            expected = f"bytes {start}-{stop-1}/{SIZE}"
            if response.status_code != 206 or response.headers.get("Content-Range") != expected:
                raise ValueError("Unexpected SEC archive range")
            data = response.read()
        if len(data) != stop - start:
            raise ValueError("Incomplete SEC archive block")
        self.cache.put_bytes(_NAMESPACE, key, data)
        return data

    def read(self, cik: int):
        import pyarrow.compute as pc
        import pyarrow.parquet as pq

        i, start, end = self.index[cik]
        with _RowGroup(start, self.block(start, end)) as source:
            file = pq.ParquetFile(source, metadata=self.meta)
            table = file.read_row_group(i, columns=_COLUMNS, use_threads=False)
            form = table.column("form")
            return table.filter(pc.or_(pc.equal(form, "10-K"), pc.equal(form, "10-Q"))).to_pylist()


def filings_for_screen(root: Path, ciks: set[int], as_of: str) -> dict[int, dict]:
    """Reuse compact issuer summaries, leaving failed downloads eligible for retry."""
    cache = DiskCache(root)
    panel = {}
    missing = []
    # After the archive date the eligible filings no longer vary by quote day.
    cutoff = min(as_of, "2026-10-05")
    for cik in sorted(ciks):
        record = cache.get_json(_PANEL, f"{cutoff}-{cik}", max_age_seconds=None)
        if record is None:
            missing.append(cik)
        else:
            panel[cik] = record
    if not missing:
        return panel
    try:
        with Archive(root) as archive:
            failures = 0
            for cik in missing:
                if cik not in archive.index:
                    continue
                try:
                    record = parse_filings(archive.read(cik), cutoff)
                    cache.put_json(_PANEL, f"{cutoff}-{cik}", record)
                    panel[cik] = record
                    failures = 0
                except (OSError, httpx.HTTPError, ValueError, KeyError):
                    log.debug("No SEC statements for %s", cik, exc_info=True)
                    failures += 1
                    if failures >= 3:
                        break
    except (ImportError, OSError, httpx.HTTPError, ValueError):
        log.warning("SEC archive unavailable for long-term screening", exc_info=True)
    return panel
