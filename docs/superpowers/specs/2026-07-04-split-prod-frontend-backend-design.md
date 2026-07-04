# Design — Ambiente di produzione con frontend e backend separati

**Data:** 2026-07-04
**Stato:** approvato (design), in attesa del piano di implementazione

## Contesto e obiettivo

Oggi il progetto ha due target di deploy:

- **dev** (`docker-compose.yml`): Postgres + backend + Nginx (serve il frontend statico e fa da proxy `/api`), pubblicato su una porta host (`3300:80`).
- **"prod"** (`docker-compose.prod.yml`): stesso stack all-in-one su una singola macchina (`gn1`), esposto via Traefik su `contrade.goldenhourai.it`.

Il frontend è un'app **React statica senza build step** (React UMD + Babel-standalone in-browser, semplici `<script>`), che chiama l'API in **same-origin**: `API_BASE = '/api/v1'` risolto contro `window.location.origin`, con Nginx che fa da proxy verso `backend:8000`.

Il vero ambiente di produzione sarà diverso: **il frontend girerà su una macchina e il backend su un'altra**, comunicando via API. Questo rompe l'assunzione same-origin.

Obiettivi di questo design:

1. Trasformare l'attuale "prod" in **staging** (all-in-one, invariato nei contenuti).
2. Progettare un **prod reale a due macchine**: frontend statico React su una, backend + Postgres sull'altra.
3. Consentire di deployare **solo il frontend** su una macchina e **solo il backend** sull'altra, partendo da un monorepo.

## Decisioni prese (vincoli)

| Tema | Decisione |
|---|---|
| Esposizione backend | **API pubblica dedicata** (`api.contrade.goldenhourai.it`), Traefik + TLS letsencrypt, CORS verso l'origine del frontend. |
| Frontend | Resta **React statico** (sia ora sia in prod). Next.js escluso. |
| Config URL API | **`config.js` runtime** generato all'avvio via `envsubst` da env var `API_BASE_URL` (vuota = same-origin; URL assoluto = prod). Stesso codice/immagine in tutti gli ambienti. |
| Reverse proxy prod | Backend: **Traefik certo**. Frontend: hosting/proxy **da coordinare con un altro team** → il frontend dev'essere un artefatto portabile e proxy-agnostico. |
| Backend prod | **Traefik → uvicorn diretto**, senza Nginx (è un'API JSON; nessun beneficio da un Nginx intermedio). |
| Strategia di deploy separato | **Deploy per immagine via GitHub Container Registry (GHCR)**: le macchine prod non clonano il codice, ricevono solo un compose sottile + `.env` che referenzia un'immagine pubblicata. |
| Namespace immagini | `ghcr.io/goldenhourai/contrade-backend` e `ghcr.io/goldenhourai/contrade-frontend`. |
| Publish | **Script manuale** ora (`scripts/publish-images.sh`); GitHub Actions documentata come passo futuro, non implementata. |

## Architettura

La produzione diventa **due deploy indipendenti** su due macchine, non un unico stack.

```
Macchina FRONTEND (gestione: altro team)      Macchina BACKEND (Traefik nostro)
┌─────────────────────────────────┐           ┌──────────────────────────────────┐
│ nginx:alpine (immagine GHCR)     │           │ Traefik  →  backend (uvicorn)    │
│  - file statici React            │  browser  │             api.contrade.gh.it   │
│  - config.js (API_BASE_URL)      │  ─────►   │  ┌────────────────────────────┐  │
│  - static-only, NIENTE /api proxy│  CORS     │  │ postgres (rete interna)    │  │
│  proxy/TLS: TBD (altro team)     │           │  └────────────────────────────┘  │
└─────────────────────────────────┘           └──────────────────────────────────┘
```

Il browser del client scarica i file statici dalla macchina frontend e poi chiama **direttamente** `https://api.contrade.goldenhourai.it/api/v1/...` (cross-origin, coperto da CORS).

## Le due immagini

### `contrade-backend`
- Sorgente: `backend/Dockerfile`, **con build context = root del repo** (`docker build -f backend/Dockerfile .`) per poter includere i dati.
- Aggiunta: `COPY data ./data` → `data/vie_contrade.csv` baked-in a `/app/data/` (oggi è bind-mount). L'immagine diventa autosufficiente: `ContradaMatcher` trova il CSV a `/app/data/vie_contrade.csv`.
- Entrypoint invariato: `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000` → le migration girano sulla macchina backend all'avvio.
- Pubblicata su `ghcr.io/goldenhourai/contrade-backend:<tag>`.

### `contrade-frontend` (nuovo `frontend/Dockerfile`)
- Base `nginx:alpine`; `COPY frontend/ /usr/share/nginx/html`.
- Nuovo `nginx/nginx.frontend.conf`: **solo static** (`location /`), **senza** `location /api/` — in prod non esiste alcun upstream `backend` su questa macchina.
- Entrypoint (`docker-entrypoint.d` o script custom): all'avvio esegue `envsubst` per generare `/usr/share/nginx/html/config.js`:
  ```js
  window.__CONFIG__ = { API_BASE: "${API_BASE_URL}" };
  ```
  Se `API_BASE_URL` è vuota, `config.js` imposta `API_BASE: ""` e il codice ricade su same-origin.
- Pubblicata su `ghcr.io/goldenhourai/contrade-frontend:<tag>`.

## Modifica al codice frontend (unica)

In `frontend/data.js`:
```js
const API_BASE = (window.__CONFIG__ && window.__CONFIG__.API_BASE) || '/api/v1';
```
In `frontend/Contrade Casa.html`, aggiungere prima di `data.js`:
```html
<script src="config.js"></script>
```
`new URL(API_BASE + path, window.location.origin)` funziona già in entrambi i casi: con base relativa (dev/staging) usa l'origin corrente; con base assoluta (prod) il secondo argomento viene ignorato dal costruttore `URL`.

**Retrocompatibilità:** con `API_BASE_URL` vuota il comportamento è identico a oggi → **dev e staging invariati**.

## I file compose

| Ambiente | File | Contenuto | Proxy/TLS |
|---|---|---|---|
| **dev** | `docker-compose.yml` *(quasi invariato)* | postgres + backend + nginx (static + proxy `/api`). Backend build context allineato alla root. Resta `build:`. | porta host `3300:80` |
| **staging** | `docker-compose.staging.yml` *(rinominato da `docker-compose.prod.yml`, contenuti invariati)* | all-in-one su gn1 | Traefik, `contrade.goldenhourai.it` |
| **prod backend** | `docker-compose.prod.backend.yml` *(nuovo)* | `postgres` + `backend` (`image:` GHCR). Label Traefik sul servizio `backend` → `api.contrade.goldenhourai.it`, entrypoint `websecure`, TLS letsencrypt, rete `traefik-public`. `CORS_ORIGINS` = origine frontend. Niente nginx. | Traefik |
| **prod frontend** | `docker-compose.prod.frontend.yml` *(nuovo)* | solo `frontend` (`image:` GHCR) + `API_BASE_URL=https://api.contrade.goldenhourai.it/api/v1`. Label Traefik **commentate/adattabili** (da coordinare con l'altro team). | TBD |

Note:
- Il rename `docker-compose.prod.yml` → `docker-compose.staging.yml` richiede di aggiornare tutti i riferimenti (CLAUDE.md, doc di migrazione dati, runbook di deploy).
- `CORS_ORIGINS` del backend prod deve includere l'origine pubblica del frontend (dominio concordato con l'altro team). In staging resta same-origin (CORS non necessario ma innocuo).

## Publish delle immagini

`scripts/publish-images.sh`:
- Builda entrambe le immagini con un `TAG` (default: git short SHA; accetta override, es. versione semver).
- `docker login ghcr.io` assunto già fatto (o via `GHCR_TOKEN`).
- `docker build -f backend/Dockerfile -t ghcr.io/goldenhourai/contrade-backend:$TAG .`
- `docker build -f frontend/Dockerfile -t ghcr.io/goldenhourai/contrade-frontend:$TAG .`
- `docker push` di entrambe; opzionale tag `latest`.

GitHub Actions (build+push su tag/release) documentata come evoluzione futura, **non** implementata in questa iterazione.

## Runbook (in CLAUDE.md)

1. **Rename prod→staging**: aggiornare i riferimenti; su gn1 il deploy usa `docker-compose.staging.yml`.
2. **Publish immagini**: `scripts/publish-images.sh <tag>`.
3. **Deploy backend prod**: sulla macchina backend, `docker-compose.prod.backend.yml` + `.env` (Postgres, `SECRET_KEY`, `CORS_ORIGINS`, `OPENROUTER_*`/`APIFY_*` se serve scraping) → `docker compose -f docker-compose.prod.backend.yml pull && up -d`.
4. **Handoff frontend prod**: consegnare all'altro team `docker-compose.prod.frontend.yml` + l'immagine GHCR + il valore `API_BASE_URL`. Loro gestiscono proxy/TLS.
5. **Seed dati prod**: la procedura `pg_dump --data-only` esistente resta valida verso la macchina backend prod (schema allineato via Alembic).

## Fuori scope (YAGNI)

- Frontend Next.js.
- GitHub Actions CI (solo documentata).
- Nginx davanti al backend.
- Repo separati frontend/backend.
- Scheduler di scraping in prod.

## Impatto sui file

**Nuovi:** `frontend/Dockerfile`, `nginx/nginx.frontend.conf`, `frontend/config.js` (o generato a runtime; committare un placeholder per dev), `docker-compose.prod.backend.yml`, `docker-compose.prod.frontend.yml`, `scripts/publish-images.sh`.
**Rinominati:** `docker-compose.prod.yml` → `docker-compose.staging.yml`.
**Modificati:** `frontend/data.js`, `frontend/Contrade Casa.html`, `backend/Dockerfile` (COPY data + context), `docker-compose.yml` (build context), `CLAUDE.md` (architettura, runbook, tabella migrazione).
