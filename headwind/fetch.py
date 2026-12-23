"""Fetch a source, hash it, and keep the raw copy before anything is derived from it.

Collection order (suite rule): fetch, hash, store the raw copy, record the times, then derive.
Raw copies go under data/raw/<source>/<sha12>.<ext> (git-ignored), and every fetch adds one line
to data/raw/index.jsonl, so a later reader can tell which bytes a number came from
(rawstore.read_fetched gives back the reply of any line, as fetched).
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from headwind import rawstore

UA = os.environ.get("HEADWIND_UA", "Mozilla/5.0 (compatible; research-collector/1.0)")
# api.eia.gov answers any User-Agent that begins "Mozilla/5.0" with an HTML "Access Denied" 403 from its edge
# (measured 23 Dec 2026); a plain product token is served.
EIA_UA = os.environ.get("HEADWIND_EIA_UA", "TIC-Headwind/1.0 (+https://headwind.theintelligence.company)")


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


RETRY_WAIT = 10   # seconds before the one retry


def _retryable(exc: Exception) -> bool:
    """A timeout, a dropped connection or a server error is tried once more; a refusal (4xx) is not."""
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code >= 500 or exc.code == 429
    return isinstance(exc, (urllib.error.URLError, TimeoutError, ConnectionError, OSError))


class LaneTimeout(BaseException):
    """The lane under way ran past its time limit (time_limit). Not an Exception on purpose: the lanes catch
    Exception around single documents, countries and lists so one failure does not lose the rest, and a lane that is
    out of time must stop as a whole and keep its last good copy, not go on to the next document."""


_deadline: float | None = None      # time.monotonic() by which the lane under way must be done; None for no limit
CHUNK = 1 << 16


@contextlib.contextmanager
def time_limit(seconds: float | None):
    """Every fetch inside the block must be over within `seconds` of its start, all of them together. A socket
    timeout limits each wait for bytes, not a download: a server that sends a little every few seconds can hold
    urlopen().read() for as long as it likes (two runs on 5 Dec 2026 sat in collection until the job was cancelled).
    So the reply is read in pieces and the clock is checked between them."""
    global _deadline
    before = _deadline
    _deadline = None if seconds is None else time.monotonic() + seconds
    try:
        yield
    finally:
        _deadline = before


def time_left() -> float | None:
    """Seconds left for the lane under way (None when no limit is set); LaneTimeout once there are none."""
    if _deadline is None:
        return None
    left = _deadline - time.monotonic()
    if left <= 0:
        raise LaneTimeout("the lane ran past its time limit")
    return left


def _read(req, timeout: float) -> bytes:
    left = time_left()
    with urllib.request.urlopen(req, timeout=timeout if left is None else max(1.0, min(timeout, left))) as resp:
        parts = []
        while True:
            part = resp.read(CHUNK)
            if not part:
                return b"".join(parts)
            parts.append(part)
            time_left()


def get(url: str, timeout: int = 60, wait: float = RETRY_WAIT, ua: str | None = None) -> bytes:
    """Fetch a URL, trying once more after a short wait when the failure looks passing (EIA timed out on
    13 and 14 Nov 2026 and answered on the next try). Inside time_limit the whole of it, the retry included,
    ends with LaneTimeout when the lane's time is up."""
    req = urllib.request.Request(url, headers={"User-Agent": ua or UA, "Accept": "*/*"})
    try:
        return _read(req, timeout)
    except Exception as exc:  # noqa: BLE001
        if not _retryable(exc):
            raise
    left = time_left()
    time.sleep(wait if left is None else min(wait, left))
    return _read(req, timeout)


def fetch(source_id: str, url: str, raw_dir: Path | None, ext: str, timeout: int = 60, getter=None,
          gz: bool = False) -> tuple[bytes, dict]:
    """Return (bytes, record). The record carries the URL, SHA-256, size and fetch time.

    gz stores the raw copy gzipped (for large files, with no time in the gzip header); the hash and size are of
    the bytes as fetched. For a source whose replies carry values that change on every request (rawstore.RULES),
    the raw copy is the reply with those values taken out, named <sha12 of the stored bytes>.stable.<ext>, and the
    index line adds `stored` (its path under raw_dir) and `rebuild` (the values, to rebuild the reply exactly)."""
    time_left()     # a lane out of time starts no further fetch, whoever does the fetching
    body = (getter or get)(url, timeout)
    sha = hashlib.sha256(body).hexdigest()
    rec = {"source_id": source_id, "url": url, "sha256": sha, "bytes": len(body), "fetched_at": now_utc()}
    if raw_dir is not None:
        dest = Path(raw_dir) / source_id
        dest.mkdir(parents=True, exist_ok=True)
        stored, recipe = rawstore.split(source_id, ext, body)
        if recipe is None:
            name = f"{sha[:12]}.{ext}"
        else:
            name = f"{hashlib.sha256(stored).hexdigest()[:12]}.stable.{ext}"
            rec["stored"] = f"{source_id}/{name}" + (".gz" if gz else "")
            rec["rebuild"] = recipe
        f = dest / (name + (".gz" if gz else ""))
        if not f.exists():
            f.write_bytes(rawstore.gzip_bytes(stored) if gz else stored)
        with (Path(raw_dir) / "index.jsonl").open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(rec) + "\n")
    return body, rec
