"""Polite, cached HTTP GET for public sources.

Every response body is cached on disk under data/raw/http_cache/ (keyed by URL), so a URL is only
fetched once. Real network requests are spaced at least 1 second apart and send a descriptive
User-Agent with no personal details.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx

CACHE_DIR = Path(__file__).resolve().parents[2] / "data" / "raw" / "http_cache"
USER_AGENT = "scotus-evidence-map/0.1 (research project; cached, 1 request/second)"
MIN_INTERVAL_S = 1.0

_last_request = 0.0
_client: httpx.Client | None = None


def _get_client() -> httpx.Client:
    global _client
    if _client is None:
        _client = httpx.Client(
            headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=60.0
        )
    return _client


def cache_path(url: str, cache_dir: Path = CACHE_DIR) -> Path:
    host = urlparse(url).netloc or "unknown"
    return cache_dir / host / hashlib.sha256(url.encode()).hexdigest()


class FetchError(RuntimeError):
    pass


def fetch(url: str, cache_dir: Path = CACHE_DIR, dest: Path | None = None) -> bytes:
    """Return the body for url, from the disk cache if present, else via one polite GET.

    If dest is given the body is stored there (e.g. a named PDF) instead of in the hash cache;
    the metadata record always goes in the hash cache.
    """
    global _last_request
    meta_path = cache_path(url, cache_dir).with_suffix(".json")
    body_path = dest or cache_path(url, cache_dir)
    if body_path.exists():
        return body_path.read_bytes()

    wait = MIN_INTERVAL_S - (time.monotonic() - _last_request)
    if wait > 0:
        time.sleep(wait)
    try:
        resp = _get_client().get(url)
    finally:
        _last_request = time.monotonic()
    if resp.status_code != 200:
        raise FetchError(f"GET {url} -> HTTP {resp.status_code}")

    body_path.parent.mkdir(parents=True, exist_ok=True)
    body_path.write_bytes(resp.content)
    meta = {
        "url": url,
        "final_url": str(resp.url),
        "status": resp.status_code,
        "content_type": resp.headers.get("content-type"),
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path.write_text(json.dumps(meta, indent=2))
    return resp.content


def fetch_json(url: str, cache_dir: Path = CACHE_DIR):
    return json.loads(fetch(url, cache_dir))
