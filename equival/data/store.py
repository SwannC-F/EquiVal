"""Where API answers are kept between requests, and between restarts.

Render's free plan puts the service to sleep after a few idle minutes and wipes its memory and
disk when it wakes, so a cache held in the process forgets everything. Three backends, picked
from the environment:

* Upstash Redis over its REST API, when UPSTASH_REDIS_REST_URL and UPSTASH_REDIS_REST_TOKEN are
  set: survives restarts and redeploys, which is what a deployment needs;
* a directory of JSON files, when EQUIVAL_CACHE_DIR is set: for local use;
* process memory otherwise.

Every entry has its own time to live: a share price goes stale in hours, a published balance
sheet in weeks.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
import urllib.request
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

_memory: dict[str, tuple[float, Any]] = {}


def backend() -> str:
    if os.environ.get("UPSTASH_REDIS_REST_URL") and os.environ.get("UPSTASH_REDIS_REST_TOKEN"):
        return "redis"
    if os.environ.get("EQUIVAL_CACHE_DIR"):
        return "disk"
    return "memory"


def _redis(*command: str) -> Any:
    url = os.environ["UPSTASH_REDIS_REST_URL"].rstrip("/")
    req = urllib.request.Request(
        url,
        data=json.dumps(list(command)).encode(),
        headers={"Authorization": f"Bearer {os.environ['UPSTASH_REDIS_REST_TOKEN']}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.load(r).get("result")


def _path(key: str) -> Path:
    digest = hashlib.sha256(key.encode()).hexdigest()[:32]
    return Path(os.environ["EQUIVAL_CACHE_DIR"]) / f"{digest}.json"


def get(key: str) -> Any | None:
    """The stored value, or None when it is missing or expired. A broken store is a miss."""
    hit = _memory.get(key)
    if hit and hit[0] > time.time():
        return hit[1]
    try:
        kind = backend()
        if kind == "redis":
            raw = _redis("GET", f"equival:{key}")
            value = json.loads(raw) if raw else None
        elif kind == "disk":
            path = _path(key)
            if not path.exists():
                return None
            entry = json.loads(path.read_text())
            value = entry["value"] if entry["expires"] > time.time() else None
        else:
            return None
    except Exception as exc:
        log.warning("cache read failed (%s): %s", backend(), exc)
        return None
    if value is not None:
        _memory[key] = (time.time() + 600, value)  # spare the remote store for ten minutes
    return value


def put(key: str, value: Any, ttl_seconds: int) -> None:
    _memory[key] = (time.time() + ttl_seconds, value)
    try:
        kind = backend()
        if kind == "redis":
            _redis("SET", f"equival:{key}", json.dumps(value), "EX", str(ttl_seconds))
        elif kind == "disk":
            path = _path(key)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"expires": time.time() + ttl_seconds, "key": key, "value": value}))
    except Exception as exc:
        log.warning("cache write failed (%s): %s", backend(), exc)


def clear_memory() -> None:
    _memory.clear()


RECENT_KEY = "recent:v2"  # v1 held the test runs on outliers; it expires on its own
RECENT_KEEP = 24
RECENT_TTL = 30 * 24 * 3600


def remember(entry: dict[str, Any]) -> None:
    """Put a company at the top of the recently valued list, once: the home page offers these so
    visitors can open a company whose data is already cached."""
    ticker = entry.get("ticker")
    items = [e for e in (get(RECENT_KEY) or []) if e.get("ticker") != ticker]
    put(RECENT_KEY, [entry, *items][:RECENT_KEEP], RECENT_TTL)


def forget(ticker: str) -> None:
    """Take a company off the list, when its latest valuation is not one to show."""
    items = get(RECENT_KEY) or []
    kept = [e for e in items if e.get("ticker") != ticker]
    if len(kept) != len(items):
        put(RECENT_KEY, kept, RECENT_TTL)


def recent(limit: int = 12) -> list[dict[str, Any]]:
    return list(get(RECENT_KEY) or [])[:limit]
