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
