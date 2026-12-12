from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
import time
from contextlib import suppress
from pathlib import Path
from typing import Any


def atomic_write(path: Path, payload: bytes) -> None:
    """Publish a complete file in an existing directory or keep its previous contents."""
    temporary_name = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=path.parent, prefix=f".{path.stem}-", suffix=".tmp", delete=False
        ) as temporary:
            temporary_name = temporary.name
            temporary.write(payload)
            temporary.flush()
            os.fsync(temporary.fileno())
        os.replace(temporary_name, path)
        temporary_name = None
    finally:
        if temporary_name is not None:
            with suppress(OSError):
                os.unlink(temporary_name)


class DiskCache:
    """Small, process-safe-enough cache for public upstream responses.

    Cache entries are content files whose modification time is their fetch time.
    Writes use atomic replacement so readers only see complete responses.
    """

    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self._write_lock = threading.Lock()

    def _path(self, namespace: str, key: str) -> Path:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        directory = self.root / namespace
        directory.mkdir(parents=True, exist_ok=True)
        return directory / f"{digest}.cache"

    def get_bytes(
        self, namespace: str, key: str, *, max_age_seconds: float | None
    ) -> bytes | None:
        path = self._path(namespace, key)
        try:
            if max_age_seconds is not None:
                age = time.time() - path.stat().st_mtime
                if age > max_age_seconds:
                    return None
            return path.read_bytes()
        except OSError:
            return None

    def put_bytes(self, namespace: str, key: str, payload: bytes) -> None:
        path = self._path(namespace, key)
        with self._write_lock:
            atomic_write(path, payload)

    def get_json(
        self, namespace: str, key: str, *, max_age_seconds: float | None
    ) -> Any | None:
        payload = self.get_bytes(namespace, key, max_age_seconds=max_age_seconds)
        if payload is None:
            return None
        try:
            return json.loads(payload)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return None

    def put_json(self, namespace: str, key: str, payload: Any) -> None:
        self.put_bytes(
            namespace,
            key,
            json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode(
                "utf-8"
            ),
        )
