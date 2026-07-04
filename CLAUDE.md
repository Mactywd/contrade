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
    scraping/      Data ingestion pipeline (runner, normalizer, apify_client, cli)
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
| `APIFY_API_TOKEN` | empty | Apify token, required for scraping to work |
| `SECRET_KEY` | changeme | Bearer token for `/api/v1/admin/*` |
| `CORS_ORIGINS` | localhost:3300 | Comma-separated allowed origins |

---

## Data pipeline

`runner.run_scraping(source)` is the entry point for one full cycle:

1. Trigger the Apify actor for `source` (`"immobiliare"` or `"idealista"`) via `apify_client.ApifyClient.scrape` and wait for the dataset
2. Normalize each item via `normalizer.NORMALIZERS[source]`
3. Upsert into `listings` (conflict on `external_id + source`)
4. Deactivate listings not seen in the last 48 h from that source

Actors used: `p9QZzUdBCGXMDuKad` (memo23/immobiliare-scraper) and `oJTRDX4iyfR3erNnv` (dz_omar/idealista-scraper-api), configured in `apify_client.py`. Search URLs (Siena, vendita + affitto) and per-actor input live in `runner.py`'s `_ACTOR_INPUT`. Requires `APIFY_API_TOKEN` in `.env`.

Each actor's real output is deeply nested and actor-specific — immobiliare flattens most fields into a `_enhanced` convenience object, idealista is flatter with `multimedia.images[].url` etc. See `normalizer.py` for the exact field mapping; don't trust the actors' public doc pages for field names, they're inaccurate — inspect a live item instead (`ApifyClient.scrape(...)` with `maxItems`/`desiredResults` small).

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
