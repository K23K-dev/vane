import os
from contextlib import nullcontext
from types import SimpleNamespace

import httpx
import pytest

from quantdesk.screener import archive as feed


def test_only_verified_ranges_are_cached_and_reused_across_sessions(tmp_path, monkeypatch):
    requests = []

    def respond(request):
        requests.append((str(request.url), request.headers["Range"]))
        return httpx.Response(206, headers={"Content-Range": f"bytes 10-13/{feed.SIZE}"}, content=b"data")

    client = httpx.Client
    monkeypatch.setattr(feed.httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(respond), **kw))
    archive = feed.Archive(tmp_path)
    with archive.client:
        assert archive.block(10, 14) == b"data"
    entry, = tmp_path.rglob("*.cache")
    os.utime(entry, (1, 1))
    reopened = feed.Archive(tmp_path)
    with reopened.client:
        assert reopened.block(10, 14) == b"data"
        assert requests == [(feed.URL, "bytes=10-13")]
        entry.write_bytes(b"cut")
        assert reopened.block(10, 14) == b"data"
    assert len(requests) == 2 and entry.read_bytes() == b"data"


@pytest.mark.parametrize("status, supplied_range, body", [
    (200, f"bytes 10-13/{feed.SIZE}", b"data"),
    (206, None, b"data"),
    (206, f"bytes 11-14/{feed.SIZE}", b"data"),
    (206, f"bytes 10-13/{feed.SIZE + 1}", b"data"),
    (206, f"bytes 10-13/{feed.SIZE}", b"cut"),
    (206, f"bytes 10-13/{feed.SIZE}", b"oversized"),
    (503, None, b"busy"),
])
def test_bad_response_cannot_poison_the_archive_cache(tmp_path, monkeypatch, status, supplied_range, body):
    def respond(request):
        headers = {"Content-Range": supplied_range} if supplied_range else {}
        return httpx.Response(status, headers=headers, content=body)

    client = httpx.Client
    monkeypatch.setattr(feed.httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(respond), **kw))
    archive = feed.Archive(tmp_path)
    with archive.client, pytest.raises((ValueError, httpx.HTTPStatusError)):
        archive.block(10, 14)
    assert not list(tmp_path.rglob("*.cache"))


def test_group_uses_archive_offsets_and_refuses_out_of_bounds_reads():
    with feed._RowGroup(10, b"abcd") as source:
        assert source.seek(11) == 11
        assert source.read(2) == b"bc"
        assert source.tell() == 13
        with pytest.raises(ValueError):
            source.read(2)
        assert source.seek(-1, os.SEEK_CUR) == 12
        assert source.read(2) == b"cd"
        assert source.seek(9 - feed.SIZE, os.SEEK_END) == 9
        with pytest.raises(ValueError):
            source.read(1)


def _filing(cik):
    return [dict(form="10-K", fp="FY", filed="2026-02-01", end="2025-12-31", accn=f"k-{cik}",
                 start=None, item="Assets", unit_type="USD", val_text="100")]


def test_missing_and_failed_issuers_are_skipped_then_retried_without_refetching_successes(tmp_path, monkeypatch):
    calls = []
    unavailable = {2, 3, 5}

    def read(cik):
        calls.append(cik)
        if cik in unavailable:
            raise httpx.ReadTimeout("offline")
        return _filing(cik)

    archive = SimpleNamespace(index={1, 2, 3, 4, 5, 6}, read=read)
    monkeypatch.setattr(feed, "Archive", lambda root: nullcontext(archive))
    panel = feed.filings_for_screen(tmp_path, set(range(1, 8)), "2026-11-01")
    assert set(panel) == {1, 4, 6}
    assert calls == [1, 2, 3, 4, 5, 6]
    assert panel[4]["annual"][0]["accession"] == "k-4"

    calls.clear()
    unavailable.clear()
    panel = feed.filings_for_screen(tmp_path, set(range(1, 8)), "2026-12-01")
    assert set(panel) == archive.index
    assert calls == [2, 3, 5]
    earlier = feed.filings_for_screen(tmp_path, {4}, "2026-01-01")
    assert earlier[4]["annual"] == []
    assert calls[-1] == 4


def test_consecutive_failures_limit_downloads_and_cached_panels_survive_archive_outage(tmp_path, monkeypatch):
    calls = []

    def read(cik):
        calls.append(cik)
        if cik != 1:
            raise ValueError("bad block")
        return _filing(cik)

    ids = {1, 2, 3, 4, 5}
    archive = SimpleNamespace(index=ids, read=read)
    monkeypatch.setattr(feed, "Archive", lambda root: nullcontext(archive))
    saved = feed.filings_for_screen(tmp_path, ids, "2026-12-11")
    assert set(saved) == {1} and calls == [1, 2, 3, 4]

    def offline(root):
        calls.append("offline")
        raise ImportError("pyarrow unavailable")

    monkeypatch.setattr(feed, "Archive", offline)
    assert feed.filings_for_screen(tmp_path, {1}, "2026-12-12") == saved
    assert "offline" not in calls
    assert feed.filings_for_screen(tmp_path, ids, "2026-12-12") == saved
    assert calls.count("offline") == 1
