"""Download listing images at ingest and serve them from /media.

Portal image URLs (esp. idealista's signed CloudFront links) expire; we fetch
them while still valid, store them on a backend volume, and hand the frontend a
stable relative /media/... path instead of the portal URL.
"""

import asyncio
import hashlib
import logging
import os
from urllib.parse import urlsplit

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

_CONTENT_TYPE_EXT = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/avif": ".avif",
}
_KNOWN_EXTS = (".jpg", ".png", ".webp", ".gif", ".avif")
_DEFAULT_EXT = ".jpg"
_MAX_CONCURRENCY = 8
_TIMEOUT = 15.0


def _media_key(url: str) -> str:
    """sha256 of the URL without its query string — stable across scrapes
    since idealista's expiring signature lives in the query."""
    parts = urlsplit(url)
    stable = f"{parts.scheme}://{parts.netloc}{parts.path}"
    return hashlib.sha256(stable.encode("utf-8")).hexdigest()


def _ext_from_content_type(content_type: str | None) -> str:
    if not content_type:
        return _DEFAULT_EXT
    base = content_type.split(";")[0].strip().lower()
    return _CONTENT_TYPE_EXT.get(base, _DEFAULT_EXT)


def _fs_path(source: str, key: str, ext: str) -> str:
    return os.path.join(settings.media_root, source, f"{key}{ext}")


def _url_path(source: str, key: str, ext: str) -> str:
    return f"{settings.media_url_prefix}/{source}/{key}{ext}"


def _find_existing(source: str, key: str) -> str | None:
    """Return the /media URL if a cached file for this key already exists."""
    for ext in _KNOWN_EXTS:
        if os.path.exists(_fs_path(source, key, ext)):
            return _url_path(source, key, ext)
    return None


def purge_unreferenced(referenced: set[str]) -> int:
    """Delete media files not present in `referenced` (set of /media URLs)."""
    root = settings.media_root
    removed = 0
    if not os.path.isdir(root):
        return 0
    for source in os.listdir(root):
        sdir = os.path.join(root, source)
        if not os.path.isdir(sdir):
            continue
        for name in os.listdir(sdir):
            if f"{settings.media_url_prefix}/{source}/{name}" in referenced:
                continue
            try:
                os.remove(os.path.join(sdir, name))
                removed += 1
            except OSError as exc:
                logger.warning("media purge failed for %s/%s: %s", source, name, exc)
    return removed


async def cache_images(
    source: str,
    urls: list[str],
    *,
    client: httpx.AsyncClient | None = None,
) -> list[str]:
    """Download `urls` to the media volume; return the /media paths that
    succeeded (input order preserved). Never raises for image failures."""
    if not urls:
        return []
    os.makedirs(os.path.join(settings.media_root, source), exist_ok=True)
    sem = asyncio.Semaphore(_MAX_CONCURRENCY)
    owns_client = client is None
    client = client or httpx.AsyncClient(timeout=_TIMEOUT, follow_redirects=True)

    async def _one(url: str) -> str | None:
        key = _media_key(url)
        existing = _find_existing(source, key)
        if existing:
            return existing
        async with sem:
            for attempt in range(2):
                try:
                    resp = await client.get(url)
                    resp.raise_for_status()
                    ext = _ext_from_content_type(resp.headers.get("content-type"))
                    fs = _fs_path(source, key, ext)
                    tmp = f"{fs}.tmp"
                    with open(tmp, "wb") as fh:
                        fh.write(resp.content)
                    os.replace(tmp, fs)  # atomic
                    return _url_path(source, key, ext)
                except Exception as exc:  # noqa: BLE001 — image failures are non-fatal
                    if attempt == 1:
                        logger.warning("image cache failed for %s: %s", url, exc)
        return None

    try:
        results = await asyncio.gather(*(_one(u) for u in urls))
    finally:
        if owns_client:
            await client.aclose()
    return [r for r in results if r]
