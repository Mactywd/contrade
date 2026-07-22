# Contrade Casa — Developer Notes

Real estate search for Siena, filtered by the city's 17 historical contrade.
Users pick a contrada; the app shows matching listings scraped from Immobiliare.it and Idealista.

Full top-down documentation of the codebase (architecture → per-file detail, including where the planned SSO login plugs in) lives in `CODEBASE.md`.

**Auth**: all auth converges in `backend/app/core/security.py`. `require_admin` protects `/admin/*` (static Bearer = `SECRET_KEY`); `require_user` is attached at router level to `/listings` and `/contrade`, and the same gate covers `/media` via middleware. It is a no-op while `AUTH_ENABLED=false`; flipping it on 401s everything user-facing until `is_authorized()` is implemented (SSO integration with an existing app, currently out of scope). `/api/v1/health` stays public.

**Integrating/enabling SSO** (full step-by-step guide: `CODEBASE.md` §9):
1. Implement the SSO flow: a new ungated router (`app/api/auth.py`, mounted WITHOUT `user_gate` under `/api/v1/auth/*`) that verifies the user against the existing app's IdP and issues this app's own session as an HttpOnly cookie — a cookie is mandatory, `/media` `<img>` requests never carry an `Authorization` header.
2. Implement `is_authorized(request)` in `security.py` (read the cookie, fallback to the `Authorization` header, validate). This is the ONLY function the gates call — no route changes needed.
3. Frontend: on 401 from `apiFetch` (`data.js`) redirect to the login flow; in split prod (cross-origin) add `credentials: 'include'` to `apiFetch` and use a `SameSite=None; Secure` cookie (`allow_credentials` is already on in CORS).
4. Only then set `AUTH_ENABLED=true` in the environment's `.env` and recreate the backend (on staging gn1: add it to `.env`, then `docker compose -f docker-compose.staging.yml up -d backend`). Enabling it before implementing `is_authorized()` locks the whole site to 401 (intended fail-closed behavior). Rollback = set it back to `false`.

---

## Architecture

```
frontend/          Static HTML/CSS/JSX served by Nginx
backend/           FastAPI app (Python 3.12, async SQLAlchemy)
  app/
    api/           REST routes: listings, contrade, admin
    db/            SQLAlchemy models + Alembic migrations
    matching/      ContradaMatcher — maps raw addresses to contrade via CSV
    scraping/      Data ingestion pipeline (runner, normalizer, apify_client, cli)
data/              vie_contrade.csv — street→contrada mapping rules
nginx/             Nginx config (reverse proxy + static file serving)
docker-compose.yml            Dev stack: Postgres + backend + Nginx, Nginx port published on host
docker-compose.staging.yml    Staging stack (single machine): same services, routed via Traefik
docker-compose.prod.backend.yml   Prod backend machine: Postgres + backend (GHCR image) via Traefik
docker-compose.prod.frontend.yml  Prod frontend machine: static React (GHCR image), runtime API_BASE_URL
```

The entire stack runs via `docker-compose up`. Nginx proxies `/api/*` to the backend and serves the frontend directly.

**`docker-compose.yml` (dev) and `docker-compose.staging.yml` (staging) are two separate, non-overlapping all-in-one targets** — one or the other runs depending on context, never both against the same Postgres volume. (Production is different: it splits into `docker-compose.prod.backend.yml` and `docker-compose.prod.frontend.yml` on two machines — see "Deployment: staging & production" below.) `nginx/nginx.conf` (listens on port 80 inside the container) is shared by dev and staging: the dev compose file remaps it to the host with `"3300:80"`; the staging compose file has no published port at all and instead relies on Traefik routing to container port 80 over the external `traefik-public` network (see Traefik labels in `docker-compose.staging.yml`). If these two ever drift out of sync (e.g. nginx's internal `listen` port changed without checking both compose files), the staging site 502s — this happened once (2026-07, commit `8aab226` changed `listen 80` → `listen 3000` for local dev without updating the Traefik label), fixed in `7fcde39`. (The prod frontend image uses a different, static-only `nginx/nginx.frontend.conf`, so it is not affected by this particular drift.)

---

## Running locally

```bash
cp .env.example .env   # fill in values as needed
docker-compose up --build
```

Migrations run automatically at startup via Alembic (`alembic upgrade head` is called inside the backend Dockerfile). The API is available at `http://localhost/api/v1/`.

**Environment variables** (see `.env.example`):

| Variable | Default | Purpose |
|---|---|---|
| `POSTGRES_*` | see example | DB connection |
| `APIFY_API_TOKEN` | empty | Apify token, required for scraping to work |
| `SECRET_KEY` | changeme | Bearer token for `/api/v1/admin/*` |
| `AUTH_ENABLED` | false | Gate `/listings`, `/contrade`, `/media` behind auth (fail-closed until `core/security.py::is_authorized` is implemented — SSO login planned) |
| `CORS_ORIGINS` | localhost:3300 | Comma-separated allowed origins |

---

## Data pipeline

`runner.run_scraping(source)` is the entry point for one full cycle:

1. Trigger the Apify actor for `source` (`"immobiliare"` or `"idealista"`) via `apify_client.ApifyClient.scrape` and wait for the dataset
2. Normalize each item via `normalizer.NORMALIZERS[source]`
3. Resolve `address_raw` via `address_resolver.resolve_addresses` (OpenRouter LLM, cached in `address_normalization_cache`) and translate `description` via `description_translator.translate_descriptions` (same LLM, cached in `description_translation_cache`) — both via `matching/openrouter_client.py`
4. Re-run `ContradaMatcher` against the LLM-resolved street/civic when available; if the LLM confidently found no real street, fall back to `_try_zone_match` (matches zone/district labels directly against the CSV) before giving up
5. Upsert into `listings` (conflict on `external_id + source`)
6. Deactivate listings not seen in the last 48 h from that source
7. Ricalcola `listings.quality_score` per tutti gli annunci attivi (vedi `scraping/quality_score.py`; backfill manuale: `python -m app.scraping.quality_score`)

When ambiguity is real (no single contrada can be assigned), the contested candidate names are kept in `contrada_candidates` (see Contrada matching below) instead of being discarded — this is what lets `/listings?contrada=` and `/contrade` counts include a listing under every contested contrada, not just show a generic "uncertain" flag.

Actors used: `p9QZzUdBCGXMDuKad` (memo23/immobiliare-scraper) and `oJTRDX4iyfR3erNnv` (dz_omar/idealista-scraper-api), configured in `apify_client.py`. Search URLs (Siena, vendita + affitto) and per-actor input live in `runner.py`'s `_ACTOR_INPUT`. Requires `APIFY_API_TOKEN` in `.env`.

Each actor's real output is deeply nested and actor-specific — immobiliare flattens most fields into a `_enhanced` convenience object, idealista is flatter with `multimedia.images[].url` etc. See `normalizer.py` for the exact field mapping; don't trust the actors' public doc pages for field names, they're inaccurate — inspect a live item instead (`ApifyClient.scrape(...)` with `maxItems`/`desiredResults` small; idealista's `desiredResults` minimum is 10).

The idealista actor runs with `detailMode: true`: the search-mode payload only carries 480×360 cover images (signed opaque CDN URLs, not upgradable), while detail mode returns full-res (~1500px) images, the real street in `ubication.title` and a native-Italian description in `propertyComment` — at ~2.5× actor cost per item. The detail payload has a completely different schema (`moreCharacteristics`, `ubication`, no `features` dict); `normalize_idealista` dispatches on shape, keeping the search-mode branch for stored `raw_data` and rollback. Reference dumps of both shapes live in `data/scrapes/` (git-ignored, regenerable).

### Running scraping

There is no scheduler — scraping only runs when triggered:

- **Manually, inside the running container:**
  ```bash
  docker compose exec backend python -m app.scraping.cli --source all   # or immobiliare / idealista
  ```
- **Via the admin API:** `POST /api/v1/admin/scraping/trigger` with `{"source": "all"}` and a `Bearer <SECRET_KEY>` header (fires in the background, poll `GET /api/v1/admin/scraping/runs` for status).
- **Via cron**, on the host, calling into the container:
  ```cron
  0 */12 * * * cd /path/to/contrade && docker compose exec -T backend python -m app.scraping.cli --source all >> /var/log/contrade-scraping.log 2>&1
  ```

---

## Deployment: staging & production

Tre target distinti, mai sovrapposti:

| Target | File | Dove | Note |
|---|---|---|---|
| **dev** | `docker-compose.yml` | locale | postgres + backend + nginx (static + proxy `/api`), porta host `3300:80` |
| **staging** | `docker-compose.staging.yml` | host `gn1` | all-in-one dietro Traefik su `contrade.goldenhourai.it` |
| **prod backend** | `docker-compose.prod.backend.yml` | macchina backend | postgres + backend (immagine GHCR), Traefik su `api.contrade.goldenhourai.it` |
| **prod frontend** | `docker-compose.prod.frontend.yml` | macchina frontend (altro team) | solo nginx static (immagine GHCR), `API_BASE_URL` verso l'API pubblica |

**In produzione frontend e backend girano su due macchine separate.** Il browser scarica il frontend statico da una macchina e chiama l'API pubblica sull'altra (cross-origin → `CORS_ORIGINS` del backend deve includere l'origine del frontend). L'URL dell'API arriva al frontend via `config.js`, rigenerato all'avvio del container dall'env var `API_BASE_URL` (vuota = same-origin, usata in dev/staging).

Le macchine prod **non clonano il repo**: ricevono solo il compose corrispondente + un `.env` e tirano l'immagine da GHCR.

### Staging (gn1)

```bash
ssh gn1
cd sites/contrade
git pull
docker compose -f docker-compose.staging.yml up -d --build
```
Non usare mai `docker compose up` senza `-f` su gn1 (punta a `docker-compose.yml`, il file dev). Se il sito va in 502, controlla con quale compose sono partiti i container (`docker compose -f docker-compose.staging.yml ps`) prima di ipotizzare un bug applicativo. Il volume `postgres_data` sopravvive a `down`/recreate finché non passi `-v`.

### Pubblicare le immagini (da questo repo)

```bash
docker login ghcr.io            # una tantum (o GHCR_USER + GHCR_TOKEN)
scripts/publish-images.sh       # tag = git short SHA, aggiorna anche :latest
# oppure: scripts/publish-images.sh v1.2.0
```

### Deploy prod — backend

Sulla macchina backend, con un `.env` (Postgres, `SECRET_KEY`, `CORS_ORIGINS` = origine frontend, eventuali `OPENROUTER_*`/`APIFY_*`) e `IMAGE_TAG`:
```bash
docker compose -f docker-compose.prod.backend.yml pull
docker compose -f docker-compose.prod.backend.yml up -d
```
Le migration Alembic girano automaticamente all'avvio del backend. Traefik rotta `api.contrade.goldenhourai.it` direttamente su uvicorn (nessun Nginx sul backend). Dopo il primo deploy con la migration 0006, popolare `quality_score` con `docker compose -f docker-compose.prod.backend.yml exec backend python -m app.scraping.quality_score` (oppure lanciare un ciclo di scraping): senza, il sort di default "best" degrada a "più recenti".

### Deploy prod — frontend (altro team)

Consegnare al team che gestisce la macchina frontend: `docker-compose.prod.frontend.yml`, l'immagine GHCR e il valore di `API_BASE_URL`. Il compose pubblica di default una porta host (`FRONTEND_PORT`, def. 8080); reverse proxy e TLS sono a carico loro (blocco Traefik alternativo commentato nel file).

### Seed dei dati in prod

La procedura `pg_dump --data-only` resta valida verso la macchina backend prod (schema allineato via Alembic), usando `docker-compose.prod.backend.yml` al posto del vecchio file prod:
```bash
# Local: dump
docker compose exec -T postgres pg_dump -U contrade -d contrade_casa \
  --data-only --disable-triggers \
  -t listings -t scraping_runs -t address_normalization_cache -t description_translation_cache \
  -F c -f /tmp/contrade_data.dump
docker compose cp postgres:/tmp/contrade_data.dump ./contrade_data.dump

# Restore sulla macchina backend prod
scp ./contrade_data.dump <backend-host>:/tmp/contrade_data.dump
ssh <backend-host> "cd <dir> && docker compose -f docker-compose.prod.backend.yml cp /tmp/contrade_data.dump postgres:/tmp/contrade_data.dump && docker compose -f docker-compose.prod.backend.yml exec -T postgres pg_restore -U contrade -d contrade_casa --data-only --disable-triggers /tmp/contrade_data.dump"
```

---

## Contrada matching

`matching/contrada_matcher.py` loads `data/vie_contrade.csv` (streets → contrada rules) and exposes `get_matcher().match(address_string) -> MatchResult`.

The CSV encodes rules per street segment: `tutti` (whole street), `pari`/`dispari` (even/odd), numeric ranges, `Confine` (border dispute). The matcher returns one of four confidence levels: `certain`, `probable`, `uncertain`, `none`.

`MatchResult` also carries `candidates: list[str]` — populated only when `confidence == "uncertain"` and the ambiguity is between 2+ real contrade (civic-rule fallback with multiple distinct-contrada CSV rows, an unparsable civic rule with a single known contrada, or `runner._try_zone_match`'s disagreeing zone segments). `contrada` itself stays `None` whenever `candidates` is non-empty — the two are mutually exclusive by construction. The pre-existing `border_rows` ("Confine") CSV branch is untouched and always yields `candidates = []`.

The matcher instance is cached via `@lru_cache` — it reads the CSV once per process. Inside Docker the CSV is at `/app/data/vie_contrade.csv`; locally it falls back to `../../data/vie_contrade.csv` relative to the module.

---

## API summary

All routes are under `/api/v1/`.

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/listings` | — | Paginated listing search with filters |
| GET | `/listings/{id}` | — | Single listing detail (includes `description`) |
| GET | `/contrade` | — | All 17 contrade with active listing counts |
| GET | `/health` | — | Liveness check |
| POST | `/admin/scraping/trigger` | Bearer | Trigger a manual scraping run |
| GET | `/admin/scraping/runs` | Bearer | Last 50 scraping run records |

Key filters on `GET /listings`: `contrada` (comma-separated), `tipo` (vendita/affitto), `prezzo_min/max`, `size_min/max`, `rooms_min`, `bathrooms_min`, `floor_min`, `source`, `sort` (best — default, quality score + freschezza | newest | price_asc | price_desc | size_asc), `page`, `per_page`. The `contrada` filter matches a listing whose `contrada` **or** `contrada_candidates` overlaps the given names — a contested/uncertain listing is filterable and counted under every contested contrada, not just a single resolved one. Same logic applies to the per-contrada counts in `GET /contrade`.

---

## Database

PostgreSQL 16. Alembic migrations in `backend/alembic/versions/`, applied in order 0001→0006:

| Migration | Adds |
|---|---|
| `0001_initial_schema` | `listings`, `scraping_runs` |
| `0002_address_normalization_cache` | `address_normalization_cache` (LLM address resolution cache) |
| `0003_listing_address_resolved_via` | `listings.address_resolved_via` (`"llm"` or `"regex"`) |
| `0004_description_translation_cache` | `description_translation_cache` (LLM translation cache) |
| `0005_listing_contrada_candidates` | `listings.contrada_candidates` (`ARRAY(String)`, default `{}`) |
| `0006_listing_quality_score` | `listings.quality_score` (Float, punteggio statico per il sort "best") |

Key tables: `listings` (one row per external listing, upserted on `external_id + source`), `scraping_runs` (log of each ingestion cycle), `address_normalization_cache` / `description_translation_cache` (keyed by content hash, avoid re-calling the LLM for previously seen addresses/descriptions).

Notable columns on `listings`: `contrada`, `contrada_confidence` (enum: certain/probable/uncertain/none), `contrada_candidates` (contested contrada names when ambiguous — see Contrada matching below), `address_resolved_via`, `is_active` (set to false when a listing disappears from the source), `raw_data` (full original JSON from the scraper).

---

## Frontend

Spec lives in `FRONTEND.md`. The planned stack is Next.js 14 + Tailwind CSS. The current `frontend/` directory contains a static HTML/JSX prototype served by Nginx — it is not the final frontend.

The frontend is public (no auth). The only CTA on a listing detail page is a link to the original portal — no contact forms, no purchase flow.
