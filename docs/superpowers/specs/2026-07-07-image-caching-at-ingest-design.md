# Image caching at ingest — design

Date: 2026-07-07
Status: approved (pending spec review)

## Problem

Idealista serves listing images as **signed CloudFront URLs** (`…?Expires=<unix>&Signature=…&Key-Pair-Id=…`) whose signature **expires ~24h after the scrape**. Once expired they return HTTP 403 `AccessDenied` regardless of `Referer`. When scraping lapses more than ~1 day, every Idealista photo on the site disappears (the frontend correctly falls back to a "foto non disponibile" placeholder). Immobiliare URLs (`https://pwm.im-cdn.it/image/<id>/m-c.jpg`) are plain and permanent, so they keep working.

The durable fix is to **download images at ingest — while the signature is still valid — and serve them ourselves**, so displayed images never depend on a portal's short-lived URL.

## Goals

- Cache images for **all sources** (Idealista + Immobiliare) to a backend-owned store, and serve them from the backend.
- Work correctly in the **split-prod** topology (frontend and backend on separate machines; scraping runs on the backend machine).
- Be efficient across repeated scrapes: don't re-download an image we already have.
- Degrade gracefully: a failed image download must not break a listing or the scrape cycle.
- Bound storage growth to live data.

## Non-goals

- No object storage / external CDN (chosen approach is a backend Docker volume). Object storage remains a future scale-up path.
- No DB schema migration — reuse the existing `listings.images` (jsonb array of strings).
- No image resizing/transcoding — store originals as fetched.
- Does not retroactively recover already-expired Idealista URLs (impossible; they 403). Caching applies from the next scrape onward.

## Architecture

### Storage & serving

- New Docker volume `media_data` mounted at `/app/media` on the backend.
- Files stored at `/app/media/<source>/<key>.<ext>` where `<source>` ∈ {`immobiliare`, `idealista`}.
- Backend mounts Starlette `StaticFiles` at `/media` with a long `Cache-Control` (files are content-addressed by URL path, effectively immutable).

### Cross-origin handling (the crux)

Stored image values are **relative paths** (`/media/idealista/ab12….jpg`), never absolute — the DB stays environment-agnostic. The frontend resolves them at render time via a `mediaUrl(value)` helper derived from the existing `API_BASE` (`window.__CONFIG__.API_BASE`, default `/api/v1`):

- Media base = `API_BASE` with a trailing `/api/v1` stripped.
  - dev/staging (same-origin, `API_BASE=/api/v1`): media base = `""` → `/media/…` (same origin).
  - prod (split, `API_BASE=https://api.contrade.goldenhourai.it/api/v1`): media base = `https://api.contrade.goldenhourai.it` → absolute backend URL.
- Resolution rule: if `value` starts with `/media/` → prepend media base; otherwise (an external URL not yet cached) → use `value` as-is. This keeps the transition period (mixed cached/uncached rows) working.

Serving per environment:
- dev/staging all-in-one: add `location /media/ { proxy_pass http://backend:8000; }` to `nginx/nginx.conf` (alongside `/api/`).
- prod backend: Traefik already routes the whole `api.contrade.goldenhourai.it` host to uvicorn, so `/media` is served by `StaticFiles` with no extra config.
- prod frontend machine: needs **nothing** — the browser fetches `/media` from the backend origin via the absolute URL. `nginx.frontend.conf` is untouched.

### Ingest flow

In `runner`, after `normalizer` produces the listing dict (with `images` = original portal URLs) and before upsert:

1. Call `image_cache.cache_images(source, urls)` (new module `app/scraping/image_cache.py`).
2. For each URL:
   - Compute `key = sha256(url_without_query_string)`. Idealista's signature lives in the query string, so stripping it yields a key that is expected to be **stable** across scrapes (the path `/s/v1/<id>` appears constant per image). Immobiliare URLs have no query, so the whole URL hashes stably. **Stability is an efficiency optimization, not a correctness requirement:** if a path turns out to vary between scrapes, we simply re-download under a new key and the old file is removed by cleanup — nothing breaks, it's just less efficient.
   - Target file `/app/media/<source>/<key>.<ext>`. If it already exists on disk → **skip download**, reuse it.
   - Otherwise download (async HTTP), derive `<ext>` from the `Content-Type` (default `.jpg`), write atomically (temp file + rename).
   - On success → local path `/media/<source>/<key>.<ext>`; on failure → skip this image.
3. Replace the listing's `images` with the list of successful `/media/…` paths (order preserved). Originals remain in `raw_data`.

Constraints: concurrency semaphore (~8 in flight), ~15s per-image timeout, 1 retry, images already capped at 10/listing by the normalizer. Image failures are logged and never abort the listing or the scrape.

### Cleanup

At the end of each `runner` cycle (after upsert + the existing 48h deactivation):

- Collect every `/media/…` path referenced by **any** `listings` row (active or inactive).
- Walk `/app/media`; delete files not in that set (orphans from delisted/changed listings).

This bounds volume size to what the DB references. Cleanup failures are logged and non-fatal.

### Backfill

Extend the existing one-off command (`app/scraping/backfill.py`) with an `images` task:

    docker compose exec -T backend python -m app.scraping.backfill images

Re-download currently-valid images for existing rows using the same `cache_images` logic and rewrite `images` to local paths. Immobiliare (permanent URLs) caches immediately; already-expired Idealista URLs are skipped (they 403) and remain external/broken until the next scrape re-populates them.

## Configuration

- `MEDIA_ROOT` (default `/app/media`) — filesystem root for the store.
- `MEDIA_URL_PREFIX` (default `/media`) — URL prefix; kept in sync with the `StaticFiles` mount.
- No secrets required.

## Deploy surface

- `media_data` volume added to `docker-compose.yml` (dev), `docker-compose.staging.yml`, `docker-compose.prod.backend.yml` (backend service, mounted `/app/media`).
- `/media` proxy `location` added to `nginx/nginx.conf` only.
- `StaticFiles` mount in `app/main.py`.
- Frontend: `mediaUrl()` helper (in `data.js`) + apply it in `ListingImage` and `Gallery` (`app.jsx`).
- No Alembic migration.

## Failure handling summary

| Failure | Behavior |
|---|---|
| One image download fails | Skip that image; keep the rest. Logged. |
| All images fail for a listing | `images: []` → frontend placeholder. Logged. |
| Media volume unwritable | Downloads fail → listings fall back to placeholders; scrape still completes. Logged. |
| Cleanup error | Logged, non-fatal. |
| Frontend gets a non-`/media/` value (uncached) | Rendered as-is (external URL). |

## Testing

- Unit: `sha256(url_without_query)` key is stable across two Idealista URLs that differ only in the signature query; extension derived from content-type; `mediaUrl()` resolution for same-origin vs split-prod bases and for pass-through of external URLs.
- `cache_images`: skips existing files; skips failed downloads; returns only successful local paths (mock HTTP).
- Cleanup: deletes only unreferenced files.
- Existing suite stays green.

## Rollout

1. Deploy the backend + compose changes (adds the volume and `/media` serving) and the frontend helper.
2. Run `backfill images` to cache currently-valid images (immobiliare immediately).
3. Idealista photos fully return once a scrape runs with caching enabled — so this pairs with running or scheduling a scrape (cron ≤12h keeps signed URLs from ever mattering).

## Open considerations (non-blocking)

- Volume growth: ~700+ listings × ≤10 images; monitor and revisit if it becomes large.
- Backend bandwidth for serving image bytes; acceptable at current scale, revisit with object storage if needed.
- `StaticFiles` sets basic caching; could add explicit long/immutable `Cache-Control` via a small wrapper if browser caching proves insufficient.
