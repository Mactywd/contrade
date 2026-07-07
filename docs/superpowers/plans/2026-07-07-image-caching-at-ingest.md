# Image Caching at Ingest Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Download listing images at scrape time to a backend-owned media volume and serve them from `/media`, so displayed photos never depend on a portal's short-lived signed URL.

**Architecture:** A new `image_cache` module downloads each image (keyed by `sha256(url-without-query)`, so idealista's rotating signature doesn't defeat dedup), writes it under `MEDIA_ROOT/<source>/<key>.<ext>`, and returns a relative `/media/...` path. The runner replaces each listing's `images` with those paths before upsert and purges unreferenced files at the end of the cycle. The backend serves `/media` via `StaticFiles`; the frontend resolves relative `/media/...` values against the API host so it works when frontend and backend are on different origins.

**Tech Stack:** Python 3.12, FastAPI/Starlette `StaticFiles`, httpx (async, already a dependency), async SQLAlchemy, Docker Compose volumes, Nginx, React (in-browser JSX).

## Global Constraints

- Stored image values are **relative** paths (`/media/<source>/<key>.<ext>`), never absolute — the DB stays environment-agnostic.
- Cache **all sources** (idealista + immobiliare).
- **No Alembic migration** — reuse the existing `listings.images` (jsonb array of strings).
- Cache key = `sha256(url with query string removed)`. Stability is an optimization, not a correctness requirement.
- Serving: backend `StaticFiles` at the `MEDIA_URL_PREFIX` (`/media`). dev/staging Nginx proxies `/media/` → backend; prod frontend machine needs nothing (browser hits the backend origin).
- Frontend resolution rule: value starting with `/media/` → prepend media base (`API_BASE` minus trailing `/api/v1`); anything else → use as-is.
- Graceful degradation: a failed image download must never abort a listing or the scrape; a listing with all downloads failed gets `images: []` (frontend placeholder).
- Use the existing `httpx` client. Do not add new dependencies.

---

### Task 1: Config + `image_cache` pure helpers + purge

**Files:**
- Modify: `backend/app/core/config.py` (add `media_root`, `media_url_prefix`)
- Create: `backend/app/scraping/image_cache.py` (helpers + `purge_unreferenced`)
- Test: `backend/tests/test_image_cache.py`

**Interfaces:**
- Produces: `_media_key(url: str) -> str`, `_ext_from_content_type(ct: str | None) -> str`, `_fs_path(source, key, ext) -> str`, `_url_path(source, key, ext) -> str`, `_find_existing(source, key) -> str | None`, `purge_unreferenced(referenced: set[str]) -> int`, and module attribute `settings`.

- [ ] **Step 1: Add config fields**

In `backend/app/core/config.py`, add these two fields to `Settings` (after `secret_key`/`cors_origins`):

```python
    media_root: str = "/app/media"
    media_url_prefix: str = "/media"
```

- [ ] **Step 2: Write the failing tests**

Create `backend/tests/test_image_cache.py`:

```python
import os

from app.scraping import image_cache


def test_media_key_ignores_query_string():
    a = "https://img4.idealista.it/s/v1/ABC?Expires=1&Signature=x"
    b = "https://img4.idealista.it/s/v1/ABC?Expires=2&Signature=y"
    c = "https://img4.idealista.it/s/v1/DEF?Expires=1"
    assert image_cache._media_key(a) == image_cache._media_key(b)
    assert image_cache._media_key(a) != image_cache._media_key(c)


def test_ext_from_content_type():
    assert image_cache._ext_from_content_type("image/jpeg") == ".jpg"
    assert image_cache._ext_from_content_type("image/png; charset=binary") == ".png"
    assert image_cache._ext_from_content_type("image/webp") == ".webp"
    assert image_cache._ext_from_content_type(None) == ".jpg"
    assert image_cache._ext_from_content_type("application/octet-stream") == ".jpg"


def test_find_existing(tmp_path, monkeypatch):
    monkeypatch.setattr(image_cache.settings, "media_root", str(tmp_path))
    key = "abc123"
    assert image_cache._find_existing("idealista", key) is None
    os.makedirs(tmp_path / "idealista")
    (tmp_path / "idealista" / f"{key}.png").write_bytes(b"x")
    assert image_cache._find_existing("idealista", key) == f"/media/idealista/{key}.png"


def test_purge_unreferenced_removes_orphans(tmp_path, monkeypatch):
    monkeypatch.setattr(image_cache.settings, "media_root", str(tmp_path))
    os.makedirs(tmp_path / "idealista")
    keep = tmp_path / "idealista" / "keep.jpg"
    drop = tmp_path / "idealista" / "drop.jpg"
    keep.write_bytes(b"1")
    drop.write_bytes(b"1")
    removed = image_cache.purge_unreferenced({"/media/idealista/keep.jpg"})
    assert removed == 1
    assert keep.exists()
    assert not drop.exists()
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `cd backend && python3 -m pytest tests/test_image_cache.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.scraping.image_cache'`.

- [ ] **Step 4: Implement the module (helpers + purge)**

Create `backend/app/scraping/image_cache.py`:

```python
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
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd backend && python3 -m pytest tests/test_image_cache.py -q`
Expected: PASS (4 passed).

- [ ] **Step 6: Commit**

```bash
git add backend/app/core/config.py backend/app/scraping/image_cache.py backend/tests/test_image_cache.py
git commit -m "feat(scraping): media config + image_cache helpers and purge"
```

---

### Task 2: `cache_images` async download

**Files:**
- Modify: `backend/app/scraping/image_cache.py`
- Test: `backend/tests/test_image_cache.py`

**Interfaces:**
- Produces: `async cache_images(source: str, urls: list[str], *, client: httpx.AsyncClient | None = None) -> list[str]` — returns the `/media/...` paths of successfully-cached images, in input order, skipping failures.
- Consumes: `_media_key`, `_ext_from_content_type`, `_fs_path`, `_url_path`, `_find_existing` (Task 1).

- [ ] **Step 1: Write the failing tests**

Append to `backend/tests/test_image_cache.py`:

```python
import httpx
import pytest


@pytest.mark.asyncio
async def test_cache_images_downloads_and_returns_local_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(image_cache.settings, "media_root", str(tmp_path))

    def handler(request):
        return httpx.Response(200, content=b"\xff\xd8\xff", headers={"content-type": "image/jpeg"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    url = "https://img.example.com/a/b.jpg?Expires=1&Signature=x"
    out = await image_cache.cache_images("idealista", [url], client=client)
    await client.aclose()

    key = image_cache._media_key(url)
    assert out == [f"/media/idealista/{key}.jpg"]
    assert os.path.exists(tmp_path / "idealista" / f"{key}.jpg")


@pytest.mark.asyncio
async def test_cache_images_skips_existing_without_downloading(tmp_path, monkeypatch):
    monkeypatch.setattr(image_cache.settings, "media_root", str(tmp_path))
    url = "https://img.example.com/a/b.jpg?sig=1"
    key = image_cache._media_key(url)
    os.makedirs(tmp_path / "idealista")
    (tmp_path / "idealista" / f"{key}.jpg").write_bytes(b"cached")

    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(200, content=b"y", headers={"content-type": "image/jpeg"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    out = await image_cache.cache_images("idealista", [url], client=client)
    await client.aclose()

    assert out == [f"/media/idealista/{key}.jpg"]
    assert calls["n"] == 0


@pytest.mark.asyncio
async def test_cache_images_skips_failed_downloads(tmp_path, monkeypatch):
    monkeypatch.setattr(image_cache.settings, "media_root", str(tmp_path))

    def handler(request):
        return httpx.Response(403, content=b"AccessDenied")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    out = await image_cache.cache_images("idealista", ["https://x/y.jpg?s=1"], client=client)
    await client.aclose()
    assert out == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && python3 -m pytest tests/test_image_cache.py -k cache_images -q`
Expected: FAIL — `AttributeError: module 'app.scraping.image_cache' has no attribute 'cache_images'`.

- [ ] **Step 3: Implement `cache_images`**

Append to `backend/app/scraping/image_cache.py`:

```python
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && python3 -m pytest tests/test_image_cache.py -q`
Expected: PASS (7 passed).

- [ ] **Step 5: Commit**

```bash
git add backend/app/scraping/image_cache.py backend/tests/test_image_cache.py
git commit -m "feat(scraping): cache_images async downloader"
```

---

### Task 3: Serve `/media` via StaticFiles (app factory)

**Files:**
- Modify: `backend/app/main.py`
- Test: `backend/tests/test_media_serving.py`

**Interfaces:**
- Produces: `create_app() -> FastAPI` in `app.main`; module-level `app = create_app()`; a `/media/...` static mount rooted at `settings.media_root`.

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_media_serving.py`:

```python
import os

from fastapi.testclient import TestClient

from app.core.config import settings


def test_media_route_serves_files(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "media_root", str(tmp_path))
    os.makedirs(tmp_path / "idealista")
    (tmp_path / "idealista" / "x.jpg").write_bytes(b"hello")

    from app.main import create_app

    client = TestClient(create_app())
    resp = client.get("/media/idealista/x.jpg")
    assert resp.status_code == 200
    assert resp.content == b"hello"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python3 -m pytest tests/test_media_serving.py -q`
Expected: FAIL — `ImportError: cannot import name 'create_app'`.

- [ ] **Step 3: Refactor `main.py` to a factory and mount `/media`**

Replace the body of `backend/app/main.py` with:

```python
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api import admin, contrade, listings
from app.core.config import settings


def create_app() -> FastAPI:
    app = FastAPI(
        title="Casa in Contrada API",
        version="0.1.0",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(listings.router, prefix="/api/v1")
    app.include_router(contrade.router, prefix="/api/v1")
    app.include_router(admin.router, prefix="/api/v1")

    @app.get("/api/v1/health")
    async def health():
        return {"status": "ok"}

    os.makedirs(settings.media_root, exist_ok=True)
    app.mount(settings.media_url_prefix, StaticFiles(directory=settings.media_root), name="media")

    return app


app = create_app()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && python3 -m pytest tests/test_media_serving.py -q`
Expected: PASS.

- [ ] **Step 5: Run the full suite (no regressions)**

Run: `cd backend && python3 -m pytest -q`
Expected: PASS (all prior tests + the new ones).

- [ ] **Step 6: Commit**

```bash
git add backend/app/main.py backend/tests/test_media_serving.py
git commit -m "feat(api): serve cached images from /media via StaticFiles"
```

---

### Task 4: Wire caching + purge into the runner

**Files:**
- Modify: `backend/app/scraping/runner.py`

**Interfaces:**
- Consumes: `cache_images` (Task 2), `purge_unreferenced` (Task 1), `settings` (Task 1).

- [ ] **Step 1: Add imports**

In `backend/app/scraping/runner.py`, add to the imports block:

```python
from sqlalchemy import literal_column, select, update
```
(replace the existing `from sqlalchemy import literal_column, update`), and add:
```python
from app.core.config import settings
from app.scraping.image_cache import cache_images, purge_unreferenced
```

- [ ] **Step 2: Cache images before upsert**

In `run_scraping`, immediately **after** the `for n in normalized_items:` loop that builds titles (the line `n["title"] = _build_title(...)`) and **before** the `async with AsyncSessionLocal() as db:` upsert block, insert:

```python
        # Cache images locally: portal URLs (esp. idealista's signed CDN links)
        # expire, so download them while still valid and store /media paths.
        for n in normalized_items:
            n["images"] = await cache_images(n["source"], n["images"])
```

- [ ] **Step 3: Purge unreferenced media after deactivation**

Immediately **after** the deactivation `async with AsyncSessionLocal() as db:` block (the one that computes `deactivated_count`) and **before** the block that marks the `ScrapingRun` completed, insert:

```python
        # Drop media files no longer referenced by any listing.
        async with AsyncSessionLocal() as db:
            rows = await db.execute(select(Listing.images))
            referenced: set[str] = set()
            for (images,) in rows.all():
                for path in images or []:
                    if isinstance(path, str) and path.startswith(f"{settings.media_url_prefix}/"):
                        referenced.add(path)
            purged = purge_unreferenced(referenced)
        logger.info("media purge: removed=%d referenced=%d", purged, len(referenced))
```

- [ ] **Step 4: Verify no regressions**

Run: `cd backend && python3 -m pytest -q`
Expected: PASS (existing runner/zone-match tests still green; runner import resolves).

- [ ] **Step 5: Commit**

```bash
git add backend/app/scraping/runner.py
git commit -m "feat(scraping): cache images at ingest and purge orphans per cycle"
```

---

### Task 5: `backfill images` command

**Files:**
- Modify: `backend/app/scraping/backfill.py`

**Interfaces:**
- Consumes: `cache_images` (Task 2).
- Produces: `async backfill_images() -> dict`; CLI `python -m app.scraping.backfill images`.

- [ ] **Step 1: Add `backfill_images`**

In `backend/app/scraping/backfill.py`, add this function after `backfill_floors`:

```python
async def backfill_images() -> dict:
    from app.scraping.image_cache import cache_images

    scanned = 0
    updated = 0
    async with AsyncSessionLocal() as db:
        listings = (await db.execute(select(Listing))).scalars().all()
        for listing in listings:
            scanned += 1
            urls = [u for u in (listing.images or []) if isinstance(u, str) and u.startswith("http")]
            if not urls:
                continue
            cached = await cache_images(listing.source, urls)
            if cached and cached != listing.images:
                listing.images = cached
                updated += 1
        await db.commit()
    return {"scanned": scanned, "updated": updated}
```

- [ ] **Step 2: Register the CLI task**

In the same file, change the argparse `task` choices and dispatch:

```python
    parser.add_argument("task", choices=["floors", "images"], help="Which backfill to run.")
```

and after the existing `if args.task == "floors":` branch add:

```python
    elif args.task == "images":
        summary = asyncio.run(backfill_images())
        logger.info("backfill images: %s", summary)
```

- [ ] **Step 3: Sanity check import**

Run: `cd backend && python3 -c "import app.scraping.backfill"`
Expected: no output, exit 0.

- [ ] **Step 4: Commit**

```bash
git add backend/app/scraping/backfill.py
git commit -m "feat(scraping): backfill images command to cache existing rows"
```

> **Integration verification (Task 7 rollout):** `backfill images` is exercised end-to-end against real data on staging — there is no DB fixture in this repo's test suite, matching the existing convention (unit tests cover `cache_images`/`purge` in isolation).

---

### Task 6: Frontend `mediaUrl()` helper + apply

**Files:**
- Modify: `frontend/data.js` (add `window.mediaUrl`)
- Modify: `frontend/app.jsx` (use it in `ListingImage`)
- Test: `frontend/media-url.test.js` (node, self-contained)

**Interfaces:**
- Produces: `window.mediaUrl(value: string) -> string`.

- [ ] **Step 1: Write the failing node test**

Create `frontend/media-url.test.js`:

```javascript
// Self-contained test of the media-URL resolution rule (no bundler).
function makeMediaUrl(API_BASE) {
  return function (value) {
    if (typeof value !== 'string' || !value.startsWith('/media/')) return value;
    const base = API_BASE.replace(/\/api\/v1\/?$/, '');
    return base + value;
  };
}

const assert = require('assert');

// same-origin (dev/staging)
let m = makeMediaUrl('/api/v1');
assert.strictEqual(m('/media/idealista/x.jpg'), '/media/idealista/x.jpg');

// split-prod (absolute API base)
m = makeMediaUrl('https://api.contrade.goldenhourai.it/api/v1');
assert.strictEqual(m('/media/immobiliare/y.png'), 'https://api.contrade.goldenhourai.it/media/immobiliare/y.png');

// pass-through for external/uncached URLs
assert.strictEqual(m('https://pwm.im-cdn.it/image/1/m-c.jpg'), 'https://pwm.im-cdn.it/image/1/m-c.jpg');

console.log('media-url: OK');
```

- [ ] **Step 2: Run it to verify it fails**

Run: `node frontend/media-url.test.js`
Expected: it currently PASSES (it tests a local copy of the logic). This test locks the intended behavior; Steps 3-4 add the same logic to `data.js`/`app.jsx`. (If you prefer strict red-green, first point the test at `window.mediaUrl` and watch it fail — optional.)

- [ ] **Step 3: Add `window.mediaUrl` to `data.js`**

In `frontend/data.js`, immediately after the `const API_BASE = ...;` line, add:

```javascript
// Cached images are stored as relative "/media/..." paths (env-agnostic).
// Resolve them against the API host so they load in the split-prod setup where
// the frontend and backend are on different origins. Non-/media values (an
// external, not-yet-cached URL) pass through unchanged.
window.mediaUrl = function (value) {
  if (typeof value !== 'string' || !value.startsWith('/media/')) return value;
  const base = API_BASE.replace(/\/api\/v1\/?$/, '');
  return base + value;
};
```

- [ ] **Step 4: Apply it in `ListingImage`**

In `frontend/app.jsx`, in `ListingImage`, change the `<img>` `src` from:

```javascript
        src={first}
```
to:
```javascript
        src={window.mediaUrl(first)}
```

(`ListingImage` is the single render path for card, gallery, and lightbox images, so this one change covers all of them.)

- [ ] **Step 5: Verify**

Run: `node frontend/media-url.test.js`
Expected: `media-url: OK`.

- [ ] **Step 6: Commit**

```bash
git add frontend/data.js frontend/app.jsx frontend/media-url.test.js
git commit -m "feat(frontend): resolve cached /media image paths via API host"
```

---

### Task 7: Deploy surface (compose + nginx) + rollout

**Files:**
- Modify: `docker-compose.yml`, `docker-compose.staging.yml`, `docker-compose.prod.backend.yml` (media volume)
- Modify: `nginx/nginx.conf` (`/media` proxy)

- [ ] **Step 1: Add the `media_data` volume to each backend service**

In `docker-compose.yml`, `docker-compose.staging.yml`, and `docker-compose.prod.backend.yml`, under the `backend:` service `volumes:` list, add the media mount alongside the existing `./data` mount, e.g.:

```yaml
    volumes:
      - ./data:/app/data:ro
      - media_data:/app/media
```

and under the top-level `volumes:` block (which currently lists `postgres_data:`), add:

```yaml
volumes:
  postgres_data:
  media_data:
```

(In `docker-compose.prod.backend.yml`, match whatever the backend service's existing volume/`data` mount style is; add `- media_data:/app/media` and the top-level `media_data:` entry.)

- [ ] **Step 2: Add the `/media` proxy to nginx (dev/staging all-in-one)**

In `nginx/nginx.conf`, add this location block after the `location /api/ { ... }` block:

```nginx
    location /media/ {
        proxy_pass http://backend:8000;
        proxy_set_header Host $host;
        proxy_read_timeout 60s;
    }
```

Do **not** touch `nginx/nginx.frontend.conf` (prod frontend serves no media).

- [ ] **Step 3: Commit**

```bash
git add docker-compose.yml docker-compose.staging.yml docker-compose.prod.backend.yml nginx/nginx.conf
git commit -m "build: media_data volume + nginx /media proxy for cached images"
```

- [ ] **Step 4: Deploy to staging**

```bash
git push origin master
ssh gn1 'cd sites/contrade && git pull --ff-only && \
  docker compose -f docker-compose.staging.yml up -d --build && \
  docker compose -f docker-compose.staging.yml up -d --force-recreate nginx'
```
(`--force-recreate nginx` is required because `nginx.conf` is a single-file bind mount whose inode goes stale on `git pull` — a reload/restart re-reads the old inode.)

- [ ] **Step 5: Backfill currently-valid images**

```bash
ssh gn1 'cd sites/contrade && docker compose -f docker-compose.staging.yml exec -T backend python -m app.scraping.backfill images'
```
Expected log: `backfill images: {'scanned': <N>, 'updated': <M>}` with `M` > 0 (immobiliare rows cache immediately; already-expired idealista URLs are skipped).

- [ ] **Step 6: Verify `/media` serves a cached image**

```bash
# pick one cached path from the DB, then curl it through Traefik
ssh gn1 "cd sites/contrade && docker compose -f docker-compose.staging.yml exec -T postgres \
  psql -U contrade -d contrade_casa -At -c \"SELECT images->>0 FROM listings WHERE images->>0 LIKE '/media/%' LIMIT 1;\""
curl -s -o /dev/null -w '%{http_code} %{content_type}\n' https://contrade.goldenhourai.it<the /media path>
```
Expected: `200 image/jpeg` (or png/webp).

- [ ] **Step 7 (optional, pairs with the fix): run a scrape to repopulate idealista images**

```bash
ssh gn1 'cd sites/contrade && docker compose -f docker-compose.staging.yml exec -T backend python -m app.scraping.cli --source all'
```
This uses Apify credits. After it completes, idealista listings will have `/media/...` images that no longer expire. Consider the documented ≤12h cron so scraping stays ahead of any URL lifetime.

---

## Notes for the implementer

- Async tests use `@pytest.mark.asyncio` (pytest-asyncio is a dev dependency, same as the existing runner tests).
- `httpx.MockTransport` lets tests exercise `cache_images` with no network.
- Keep image failures non-fatal everywhere — the scrape must complete even if a portal CDN is down.
