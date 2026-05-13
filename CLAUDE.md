# Contrade Casa — Developer Notes

Real estate search for Siena, filtered by the city's 17 historical contrade.
Users pick a contrada; the app shows matching listings scraped from Immobiliare.it and Idealista.

---

## Architecture

```
frontend/          Static HTML/CSS/JSX served by Nginx
backend/           FastAPI app (Python 3.12, async SQLAlchemy)
  app/
    api/           REST routes: listings, contrade, admin
    db/            SQLAlchemy models + Alembic migrations
    matching/      ContradaMatcher — maps raw addresses to contrade via CSV
    scraping/      Data ingestion pipeline (runner, normalizer, scheduler)
data/              vie_contrade.csv — street→contrada mapping rules
nginx/             Nginx config (reverse proxy + static file serving)
docker-compose.yml Postgres + backend + Nginx
```

The entire stack runs via `docker-compose up`. Nginx proxies `/api/*` to the backend and serves the frontend directly.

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
| `APIFY_API_TOKEN` | empty | Apify token (unused while placeholder mode is active) |
| `SECRET_KEY` | changeme | Bearer token for `/api/v1/admin/*` |
| `CORS_ORIGINS` | localhost:3000 | Comma-separated allowed origins |
| `SCRAPING_INTERVAL_HOURS` | 12 | How often the scheduler fires |

---

## Data pipeline

`runner.run_scraping(source)` is the entry point for one full cycle:

1. Fetch raw items for `source` (`"immobiliare"` or `"idealista"`)
2. Normalize each item via `normalizer.NORMALIZERS[source]`
3. Upsert into `listings` (conflict on `external_id + source`)
4. Deactivate listings not seen in the last 48 h from that source

The scheduler (`apscheduler`) fires `run_scraping` for both sources every `SCRAPING_INTERVAL_HOURS`. Manual trigger: `POST /api/v1/admin/scraping/trigger` with `{"source": "all"}` and a `Bearer <SECRET_KEY>` header.

### Placeholder mode (current)

Live Apify calls are disabled. `runner.py` calls `placeholder.get_placeholder_items(source)` instead, which returns 5 hardcoded listings per source with realistic Siena addresses and `placehold.co` image URLs. The rest of the pipeline (normalize → upsert → deactivate) runs unchanged.

### Re-enabling Apify

1. In `runner.py`, replace the `get_placeholder_items` import and call:

   ```python
   # remove:
   from app.scraping.placeholder import get_placeholder_items
   ...
   raw_items = get_placeholder_items(source)

   # add back:
   from app.scraping.apify_client import ACTOR_IDEALISTA, ACTOR_IMMOBILIARE, get_apify_client
   ...
   _ACTOR_MAP = {"immobiliare": ACTOR_IMMOBILIARE, "idealista": ACTOR_IDEALISTA}
   _ACTOR_INPUT = { ... }   # see git history for the original inputs
   ...
   client = get_apify_client()
   raw_items = await client.scrape(_ACTOR_MAP[source], _ACTOR_INPUT[source])
   ```

2. Set `APIFY_API_TOKEN` in `.env`.
3. The `ApifyClient` in `scraping/apify_client.py` is fully intact — no changes needed there.

---

## Contrada matching

`matching/contrada_matcher.py` loads `data/vie_contrade.csv` (streets → contrada rules) and exposes `get_matcher().match(address_string) -> MatchResult`.

The CSV encodes rules per street segment: `tutti` (whole street), `pari`/`dispari` (even/odd), numeric ranges, `Confine` (border dispute). The matcher returns one of four confidence levels: `certain`, `probable`, `uncertain`, `none`.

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

Key filters on `GET /listings`: `contrada` (comma-separated), `tipo` (vendita/affitto), `prezzo_min/max`, `size_min/max`, `rooms_min`, `bathrooms_min`, `floor_min`, `source`, `sort`, `page`, `per_page`.

---

## Database

PostgreSQL 16. Single Alembic migration at `backend/alembic/versions/0001_initial_schema.py`.

Key tables: `listings` (one row per external listing, upserted on `external_id + source`), `scraping_runs` (log of each ingestion cycle).

Notable columns on `listings`: `contrada`, `contrada_confidence` (enum: certain/probable/uncertain/none), `is_active` (set to false when a listing disappears from the source), `raw_data` (full original JSON from the scraper).

---

## Frontend

Spec lives in `FRONTEND.md`. The planned stack is Next.js 14 + Tailwind CSS. The current `frontend/` directory contains a static HTML/JSX prototype served by Nginx — it is not the final frontend.

The frontend is public (no auth). The only CTA on a listing detail page is a link to the original portal — no contact forms, no purchase flow.
