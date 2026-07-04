# Split Frontend/Backend Production Environment — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Trasformare l'attuale deploy "prod" all-in-one in un ambiente **staging**, e introdurre un vero ambiente di **produzione a due macchine** (frontend React statico su una, backend + Postgres sull'altra) deployato per immagine via GHCR.

**Architecture:** La produzione diventa due deploy indipendenti. Il backend è esposto pubblicamente via Traefik su `api.contrade.goldenhourai.it` (CORS abilitato); il frontend statico chiama quell'URL cross-origin. L'URL dell'API arriva al frontend via `config.js` generato a runtime dall'env var `API_BASE_URL`. Le macchine prod non clonano il codice: ricevono un compose sottile che referenzia un'immagine GHCR.

**Tech Stack:** Docker / docker-compose, Nginx (frontend statico), FastAPI + uvicorn (backend), Postgres 16, Traefik (label-based routing), GitHub Container Registry (GHCR), React UMD + Babel-standalone (frontend senza build step).

## Global Constraints

- **Frontend senza build step**: React UMD + Babel-standalone caricati via `<script>`; nessun bundler. Le modifiche restano JS/HTML plain servito staticamente.
- **Retrocompatibilità dev/staging**: con `API_BASE_URL` vuota il frontend deve comportarsi esattamente come oggi (same-origin `/api/v1`).
- **Namespace immagini**: `ghcr.io/goldenhourai/contrade-backend` e `ghcr.io/goldenhourai/contrade-frontend` (override possibile via env `REGISTRY` nello script di publish).
- **Domini prod**: backend `api.contrade.goldenhourai.it`; frontend dominio da concordare con l'altro team (default documentato `contrade.goldenhourai.it`).
- **`docker-compose.yml` = dev, `docker-compose.staging.yml` = staging all-in-one, `docker-compose.prod.backend.yml` / `docker-compose.prod.frontend.yml` = prod**. Non mescolare mai i target.
- **Backend prod = Traefik → uvicorn diretto** (nessun Nginx sul backend).
- **CSV baked-in**: `data/vie_contrade.csv` deve finire dentro l'immagine backend a `/app/data/vie_contrade.csv`.
- **Publish manuale** via `scripts/publish-images.sh`; nessuna CI in questa iterazione.

---

### Task 1: Frontend — URL API configurabile a runtime

Rende l'`API_BASE` del frontend configurabile via `window.__CONFIG__`, con fallback same-origin. Introduce un `config.js` placeholder (vuoto) usato in dev/staging; in prod verrà rigenerato dall'immagine (Task 3).

**Files:**
- Create: `frontend/config.js`
- Modify: `frontend/data.js:4`
- Modify: `frontend/Contrade Casa.html` (blocco `<script>` in fondo al `<body>`)

**Interfaces:**
- Produces: variabile globale `window.__CONFIG__ = { API_BASE: string }`. Se assente o `API_BASE` vuota, `frontend/data.js` usa `'/api/v1'`.

- [ ] **Step 1: Creare il config placeholder**

`frontend/config.js`:
```js
// Runtime configuration del frontend.
// In dev/staging questo file viene servito così com'è (API_BASE vuota = same-origin).
// Nell'immagine di produzione (contrade-frontend) viene RIGENERATO all'avvio del
// container dall'env var API_BASE_URL (vedi frontend/docker-entrypoint-config.sh).
window.__CONFIG__ = { API_BASE: "" };
```

- [ ] **Step 2: Usare il config in data.js**

In `frontend/data.js`, sostituire la riga 4:
```js
const API_BASE = '/api/v1';
```
con:
```js
const API_BASE = (window.__CONFIG__ && window.__CONFIG__.API_BASE) || '/api/v1';
```

- [ ] **Step 3: Caricare config.js nell'HTML prima di data.js**

In `frontend/Contrade Casa.html`, nel blocco in fondo al `<body>`, aggiungere la riga `config.js` **prima** di `data.js`:
```html
  <div id="root"></div>

  <script src="config.js"></script>
  <script src="data.js"></script>
  <script type="text/babel" src="components.jsx"></script>
  <script type="text/babel" src="filters.jsx"></script>
  <script type="text/babel" src="app.jsx"></script>
```

- [ ] **Step 4: Verificare la logica di fallback**

Run:
```bash
node -e '
globalThis.window = {};
const src = require("fs").readFileSync("frontend/data.js","utf8").split("\n")[3];
eval(src.replace("const ", "var "));
console.log("fallback:", API_BASE);
window.__CONFIG__ = { API_BASE: "https://api.example/api/v1" };
eval(src.replace("const ", "var "));
console.log("configured:", API_BASE);
'
```
Expected:
```
fallback: /api/v1
configured: https://api.example/api/v1
```

- [ ] **Step 5: Verificare che il dev stack sia invariato (same-origin)**

Run:
```bash
docker compose up -d --build
sleep 5
curl -s http://localhost:3300/config.js
curl -s "http://localhost:3300/api/v1/health"
docker compose down
```
Expected: `config.js` restituisce `window.__CONFIG__ = { API_BASE: "" };` e `/api/v1/health` restituisce `{"status":"ok"}` (proxy same-origin ancora funzionante).

- [ ] **Step 6: Commit**

```bash
git add frontend/config.js frontend/data.js "frontend/Contrade Casa.html"
git commit -m "feat(frontend): runtime-configurable API base via window.__CONFIG__

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

### Task 2: Backend — immagine autosufficiente (CSV baked-in, build context = root)

Sposta il build context del backend alla root del repo e ci copia dentro `data/`, così l'immagine contiene il CSV e non dipende più dal bind-mount. Il dev continua a fare `build:` con override del CSV via bind-mount.

**Files:**
- Modify: `backend/Dockerfile`
- Modify: `docker-compose.yml` (servizio `backend`, chiave `build`)
- Create: `.dockerignore` (root)

**Interfaces:**
- Produces: immagine backend con `/app/data/vie_contrade.csv` presente; `ContradaMatcher` lo trova al path Docker già usato (`/app/data/vie_contrade.csv`).

- [ ] **Step 1: Riscrivere backend/Dockerfile con context root**

`backend/Dockerfile` (interamente):
```dockerfile
FROM python:3.12-slim

WORKDIR /app

RUN pip install poetry==1.8.3 && \
    poetry config virtualenvs.create false

COPY backend/pyproject.toml backend/poetry.lock* ./
RUN poetry install --no-root --no-dev

COPY backend/ ./
COPY data ./data

EXPOSE 8000

CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
```

- [ ] **Step 2: Creare .dockerignore per tenere leggero il context**

`.dockerignore` (root):
```
.git
*.dump
docs/
**/__pycache__/
*.pyc
.env
.env.*
```

- [ ] **Step 3: Aggiornare il build context in docker-compose.yml**

In `docker-compose.yml`, nel servizio `backend`, sostituire:
```yaml
  backend:
    build: ./backend
```
con:
```yaml
  backend:
    build:
      context: .
      dockerfile: backend/Dockerfile
```
(La riga `volumes: - ./data:/app/data:ro` resta: in dev sovrascrive il CSV baked-in con quello live.)

- [ ] **Step 4: Buildare l'immagine backend e verificare il CSV**

Run:
```bash
docker build -f backend/Dockerfile -t contrade-backend:test .
docker run --rm contrade-backend:test ls -l /app/data/vie_contrade.csv
```
Expected: il file `/app/data/vie_contrade.csv` è elencato (nessun errore "No such file").

- [ ] **Step 5: Verificare che i test backend passino (nessuna regressione matcher)**

Run:
```bash
docker run --rm -w /app contrade-backend:test sh -c "pip install pytest pytest-asyncio -q && pytest tests/ -q"
```
Expected: i test in `backend/tests/` passano (matcher trova il CSV baked-in).

- [ ] **Step 6: Commit**

```bash
git add backend/Dockerfile docker-compose.yml .dockerignore
git commit -m "build(backend): self-contained image with baked-in data CSV (root context)

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

### Task 3: Immagine frontend di produzione (Nginx static-only + config.js runtime)

Crea l'immagine `contrade-frontend`: Nginx che serve i file statici React, con una conf **senza** proxy `/api` e un entrypoint che rigenera `config.js` da `API_BASE_URL` all'avvio.

**Files:**
- Create: `nginx/nginx.frontend.conf`
- Create: `frontend/docker-entrypoint-config.sh`
- Create: `frontend/Dockerfile`

**Interfaces:**
- Consumes: `window.__CONFIG__` / fallback definiti in Task 1.
- Produces: immagine che, dato `API_BASE_URL`, serve `config.js` con `window.__CONFIG__ = { API_BASE: "<valore>" };`.

- [ ] **Step 1: Conf Nginx solo-static**

`nginx/nginx.frontend.conf`:
```nginx
server {
    listen 80;

    client_max_body_size 10M;

    # Solo file statici: in produzione il browser chiama l'API pubblica
    # cross-origin, quindi qui NON c'è alcun proxy /api né upstream backend.
    location / {
        root /usr/share/nginx/html;
        index "Contrade Casa.html";
        try_files $uri $uri/ "/Contrade Casa.html";
    }
}
```

- [ ] **Step 2: Entrypoint che genera config.js**

`frontend/docker-entrypoint-config.sh`:
```sh
#!/bin/sh
set -e

# Rigenera config.js dall'env var API_BASE_URL all'avvio del container.
# Vuota -> API_BASE "" -> il frontend ricade su same-origin (/api/v1).
: "${API_BASE_URL:=}"

cat > /usr/share/nginx/html/config.js <<EOF
window.__CONFIG__ = { API_BASE: "${API_BASE_URL}" };
EOF

echo "config.js generato con API_BASE=\"${API_BASE_URL}\""
```
(L'immagine `nginx:alpine` esegue automaticamente ogni script in `/docker-entrypoint.d/` prima di avviare Nginx.)

- [ ] **Step 3: Dockerfile del frontend**

`frontend/Dockerfile`:
```dockerfile
FROM nginx:alpine

COPY nginx/nginx.frontend.conf /etc/nginx/conf.d/default.conf
COPY frontend/ /usr/share/nginx/html/
COPY frontend/docker-entrypoint-config.sh /docker-entrypoint.d/40-generate-config.sh
RUN chmod +x /docker-entrypoint.d/40-generate-config.sh
```

- [ ] **Step 4: Buildare l'immagine frontend**

Run:
```bash
docker build -f frontend/Dockerfile -t contrade-frontend:test .
```
Expected: build completata senza errori.

- [ ] **Step 5: Verificare la generazione di config.js con API_BASE_URL impostata**

Run:
```bash
docker run --rm -d --name fe-test -e API_BASE_URL="https://api.contrade.goldenhourai.it/api/v1" -p 8085:80 contrade-frontend:test
sleep 3
curl -s http://localhost:8085/config.js
curl -s -o /dev/null -w "%{http_code}\n" "http://localhost:8085/Contrade Casa.html"
docker rm -f fe-test
```
Expected: `config.js` = `window.__CONFIG__ = { API_BASE: "https://api.contrade.goldenhourai.it/api/v1" };` e l'HTML risponde `200`.

- [ ] **Step 6: Verificare il fallback con API_BASE_URL vuota**

Run:
```bash
docker run --rm -d --name fe-test2 -p 8086:80 contrade-frontend:test
sleep 3
curl -s http://localhost:8086/config.js
docker rm -f fe-test2
```
Expected: `config.js` = `window.__CONFIG__ = { API_BASE: "" };`.

- [ ] **Step 7: Commit**

```bash
git add nginx/nginx.frontend.conf frontend/docker-entrypoint-config.sh frontend/Dockerfile
git commit -m "feat(frontend): production Nginx image with runtime config.js generation

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

### Task 4: Rinominare il compose prod attuale in staging

Rinomina `docker-compose.prod.yml` → `docker-compose.staging.yml` e aggiorna i riferimenti testuali che oggi indicano quel file come "prod". Nota: il build-context del servizio `backend` in questo file è già stato allineato (`context: .` / `dockerfile: backend/Dockerfile`) durante il fix del Task 2, perché il Dockerfile root-context lo richiede — non toccarlo oltre.

**Files:**
- Rename: `docker-compose.prod.yml` → `docker-compose.staging.yml`
- Modify: `CLAUDE.md` (riferimenti a `docker-compose.prod.yml` che indicano l'ambiente all-in-one)

**Interfaces:**
- Produces: nome file `docker-compose.staging.yml` usato dal deploy su gn1.

- [ ] **Step 1: Rinominare il file con git**

Run:
```bash
git mv docker-compose.prod.yml docker-compose.staging.yml
```

- [ ] **Step 2: Aggiornare i riferimenti in CLAUDE.md**

In `CLAUDE.md`, sostituire ogni occorrenza di `docker-compose.prod.yml` con `docker-compose.staging.yml` **tranne** quelle nella sezione "Production deployment" che verrà riscritta nel Task 8 (in questo task ci si limita al rename meccanico; la riscrittura concettuale prod↔staging è nel Task 8). In pratica, aggiornare le menzioni nella sezione "Architecture" e nel commento sul drift dei port:
```
docker-compose.prod.yml  Production stack: same services, routed via Traefik instead of a published port
```
→
```
docker-compose.staging.yml  Staging stack (single machine): same services, routed via Traefik instead of a published port
```
e, nel paragrafo sul drift nginx/Traefik, `docker-compose.prod.yml` → `docker-compose.staging.yml`.

- [ ] **Step 3: Verificare che il compose staging sia valido**

Run:
```bash
docker compose -f docker-compose.staging.yml config >/dev/null && echo "staging compose OK"
```
Expected: `staging compose OK`.

- [ ] **Step 4: Commit**

```bash
git add -A
git commit -m "refactor(deploy): rename docker-compose.prod.yml to docker-compose.staging.yml

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

### Task 5: Compose di produzione — backend

Crea `docker-compose.prod.backend.yml`: Postgres + backend (immagine GHCR) con Traefik che rotta `api.contrade.goldenhourai.it` direttamente su uvicorn (`:8000`). Nessun Nginx, nessun bind-mount dei dati.

**Files:**
- Create: `docker-compose.prod.backend.yml`

**Interfaces:**
- Consumes: immagine `ghcr.io/goldenhourai/contrade-backend:${IMAGE_TAG}` (Task 2 + Task 7).
- Produces: API pubblica su `https://api.contrade.goldenhourai.it/api/v1`.

- [ ] **Step 1: Scrivere il compose backend**

`docker-compose.prod.backend.yml`:
```yaml
services:
  postgres:
    image: postgres:16-alpine
    volumes:
      - postgres_data:/var/lib/postgresql/data
    environment:
      POSTGRES_DB: ${POSTGRES_DB}
      POSTGRES_USER: ${POSTGRES_USER}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER} -d ${POSTGRES_DB}"]
      interval: 10s
      timeout: 5s
      retries: 5
    networks:
      - internal
    restart: unless-stopped

  backend:
    image: ghcr.io/goldenhourai/contrade-backend:${IMAGE_TAG:-latest}
    depends_on:
      postgres:
        condition: service_healthy
    env_file: .env
    networks:
      - internal
      - traefik-public
    restart: unless-stopped
    labels:
      - "traefik.enable=true"
      - "traefik.docker.network=traefik-public"
      # HTTPS router -> uvicorn :8000 (nessun Nginx davanti)
      - "traefik.http.routers.contrade-api.rule=Host(`api.contrade.goldenhourai.it`)"
      - "traefik.http.routers.contrade-api.entrypoints=websecure"
      - "traefik.http.routers.contrade-api.tls.certresolver=letsencrypt"
      - "traefik.http.routers.contrade-api.service=contrade-api"
      - "traefik.http.services.contrade-api.loadbalancer.server.port=8000"
      # HTTP -> HTTPS redirect
      - "traefik.http.routers.contrade-api-http.rule=Host(`api.contrade.goldenhourai.it`)"
      - "traefik.http.routers.contrade-api-http.entrypoints=web"
      - "traefik.http.routers.contrade-api-http.middlewares=redirect-to-https"
      - "traefik.http.middlewares.redirect-to-https.redirectscheme.scheme=https"
      - "traefik.http.middlewares.redirect-to-https.redirectscheme.permanent=true"

volumes:
  postgres_data:

networks:
  internal:
    driver: bridge
  traefik-public:
    external: true
```

- [ ] **Step 2: Validare il compose**

Run:
```bash
POSTGRES_DB=x POSTGRES_USER=x POSTGRES_PASSWORD=x IMAGE_TAG=latest \
  docker compose -f docker-compose.prod.backend.yml config >/dev/null && echo "prod backend compose OK"
```
Expected: `prod backend compose OK`.

- [ ] **Step 3: Commit**

```bash
git add docker-compose.prod.backend.yml
git commit -m "feat(deploy): production backend compose (GHCR image, Traefik api domain)

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

### Task 6: Compose di produzione — frontend

Crea `docker-compose.prod.frontend.yml`: solo il servizio frontend (immagine GHCR) con `API_BASE_URL` verso l'API pubblica. Espone una porta host di default (portabile ovunque) e documenta l'alternativa Traefik da concordare con l'altro team.

**Files:**
- Create: `docker-compose.prod.frontend.yml`

**Interfaces:**
- Consumes: immagine `ghcr.io/goldenhourai/contrade-frontend:${IMAGE_TAG}` (Task 3 + Task 7); env `API_BASE_URL`.

- [ ] **Step 1: Scrivere il compose frontend**

`docker-compose.prod.frontend.yml`:
```yaml
services:
  frontend:
    image: ghcr.io/goldenhourai/contrade-frontend:${IMAGE_TAG:-latest}
    environment:
      # URL pubblico dell'API backend (macchina separata). Cross-origin: il
      # backend deve avere questa origine in CORS_ORIGINS.
      API_BASE_URL: ${API_BASE_URL:-https://api.contrade.goldenhourai.it/api/v1}
    restart: unless-stopped
    # Default portabile: pubblica una porta host. Il team che gestisce la
    # macchina frontend può mettere davanti il proprio reverse proxy / TLS.
    ports:
      - "${FRONTEND_PORT:-8080}:80"

    # --- ALTERNATIVA: Traefik sulla macchina frontend (da coordinare) ---
    # Se la macchina ha un Traefik con rete esterna `traefik-public`,
    # rimuovere il blocco `ports` sopra e scommentare quanto segue:
    #
    # networks:
    #   - traefik-public
    # labels:
    #   - "traefik.enable=true"
    #   - "traefik.docker.network=traefik-public"
    #   - "traefik.http.routers.contrade-fe.rule=Host(`contrade.goldenhourai.it`)"
    #   - "traefik.http.routers.contrade-fe.entrypoints=websecure"
    #   - "traefik.http.routers.contrade-fe.tls.certresolver=letsencrypt"
    #   - "traefik.http.routers.contrade-fe.service=contrade-fe"
    #   - "traefik.http.services.contrade-fe.loadbalancer.server.port=80"
    #   - "traefik.http.routers.contrade-fe-http.rule=Host(`contrade.goldenhourai.it`)"
    #   - "traefik.http.routers.contrade-fe-http.entrypoints=web"
    #   - "traefik.http.routers.contrade-fe-http.middlewares=redirect-to-https"
    #   - "traefik.http.middlewares.redirect-to-https.redirectscheme.scheme=https"
    #   - "traefik.http.middlewares.redirect-to-https.redirectscheme.permanent=true"

# Scommentare insieme al blocco Traefik sopra:
# networks:
#   traefik-public:
#     external: true
```

- [ ] **Step 2: Validare il compose**

Run:
```bash
IMAGE_TAG=latest docker compose -f docker-compose.prod.frontend.yml config >/dev/null && echo "prod frontend compose OK"
```
Expected: `prod frontend compose OK`.

- [ ] **Step 3: Commit**

```bash
git add docker-compose.prod.frontend.yml
git commit -m "feat(deploy): production frontend compose (GHCR image, runtime API_BASE_URL)

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

### Task 7: Script di publish delle immagini su GHCR

Crea lo script che builda e pusha entrambe le immagini con un tag.

**Files:**
- Create: `scripts/publish-images.sh`

**Interfaces:**
- Produces: immagini `ghcr.io/goldenhourai/contrade-backend:<tag>` e `:latest`, `ghcr.io/goldenhourai/contrade-frontend:<tag>` e `:latest`.

- [ ] **Step 1: Scrivere lo script**

`scripts/publish-images.sh`:
```bash
#!/usr/bin/env bash
set -euo pipefail

# Builda e pusha le immagini backend e frontend su GHCR.
# Uso: scripts/publish-images.sh [TAG]
#   TAG default = git short SHA. Applica anche il tag :latest.
# Env:
#   REGISTRY   default ghcr.io/goldenhourai
#   GHCR_USER, GHCR_TOKEN  se presenti, esegue il login automatico
# Requisiti: `docker login ghcr.io` gia' fatto (o GHCR_USER+GHCR_TOKEN).

REGISTRY="${REGISTRY:-ghcr.io/goldenhourai}"
TAG="${1:-$(git rev-parse --short HEAD)}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [ -n "${GHCR_TOKEN:-}" ] && [ -n "${GHCR_USER:-}" ]; then
  echo "$GHCR_TOKEN" | docker login ghcr.io -u "$GHCR_USER" --password-stdin
fi

echo "==> Build backend  $REGISTRY/contrade-backend:$TAG"
docker build -f backend/Dockerfile \
  -t "$REGISTRY/contrade-backend:$TAG" \
  -t "$REGISTRY/contrade-backend:latest" .

echo "==> Build frontend $REGISTRY/contrade-frontend:$TAG"
docker build -f frontend/Dockerfile \
  -t "$REGISTRY/contrade-frontend:$TAG" \
  -t "$REGISTRY/contrade-frontend:latest" .

echo "==> Push"
docker push "$REGISTRY/contrade-backend:$TAG"
docker push "$REGISTRY/contrade-backend:latest"
docker push "$REGISTRY/contrade-frontend:$TAG"
docker push "$REGISTRY/contrade-frontend:latest"

echo "==> Fatto. Tag: $TAG"
```

- [ ] **Step 2: Renderlo eseguibile**

Run:
```bash
chmod +x scripts/publish-images.sh
```

- [ ] **Step 3: Verificare sintassi e build locale (senza push)**

Run:
```bash
bash -n scripts/publish-images.sh && echo "sintassi OK"
docker build -f backend/Dockerfile -t contrade-backend:localcheck .
docker build -f frontend/Dockerfile -t contrade-frontend:localcheck .
```
Expected: `sintassi OK` ed entrambe le build completano senza errori.

- [ ] **Step 4: Commit**

```bash
git add scripts/publish-images.sh
git commit -m "chore(deploy): add GHCR image publish script

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

### Task 8: Documentazione — runbook prod, staging e .env.example

Riscrive la sezione deployment di CLAUDE.md distinguendo staging (all-in-one su gn1) e prod (due macchine, per immagine), e allinea `.env.example` alle nuove variabili.

**Files:**
- Modify: `CLAUDE.md` (sezione "Production deployment" → "Deployment: staging & production"; sezione "Architecture")
- Modify: `.env.example`

**Interfaces:**
- Consumes: tutti i file creati nei Task 1–7.

- [ ] **Step 1: Aggiornare .env.example con le variabili prod**

In `.env.example`, in fondo aggiungere:
```
# --- Produzione (deploy per immagine GHCR) ---
# Tag immagine da deployare (default: latest)
IMAGE_TAG=latest
# Frontend prod: URL pubblico dell'API backend (macchina separata)
API_BASE_URL=https://api.contrade.goldenhourai.it/api/v1
# Frontend prod: porta host pubblicata (se non si usa Traefik sulla macchina frontend)
FRONTEND_PORT=8080
```
E aggiornare il commento di `CORS_ORIGINS` per chiarire che in prod deve includere l'origine pubblica del frontend:
```
# In prod: includere l'origine pubblica del frontend, es. https://contrade.goldenhourai.it
CORS_ORIGINS=http://localhost:3300,https://yourdomain.com
```

- [ ] **Step 2: Riscrivere la sezione deployment di CLAUDE.md**

In `CLAUDE.md`, sostituire l'intera sezione `## Production deployment` (fino a prima di `## Contrada matching`) con:
```markdown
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
Le migration Alembic girano automaticamente all'avvio del backend. Traefik rotta `api.contrade.goldenhourai.it` direttamente su uvicorn (nessun Nginx sul backend).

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
```

- [ ] **Step 3: Aggiornare la tabella Architecture in CLAUDE.md**

In `CLAUDE.md`, nel blocco ```` ``` ```` sotto "## Architecture", aggiornare le righe dei compose così:
```
docker-compose.yml            Dev stack: Postgres + backend + Nginx, Nginx port published on host
docker-compose.staging.yml    Staging stack (single machine): same services, routed via Traefik
docker-compose.prod.backend.yml   Prod backend machine: Postgres + backend (GHCR image) via Traefik
docker-compose.prod.frontend.yml  Prod frontend machine: static React (GHCR image), runtime API_BASE_URL
```

- [ ] **Step 4: Verificare che tutti i compose siano ancora validi**

Run:
```bash
docker compose -f docker-compose.yml config >/dev/null && echo dev OK
docker compose -f docker-compose.staging.yml config >/dev/null && echo staging OK
POSTGRES_DB=x POSTGRES_USER=x POSTGRES_PASSWORD=x docker compose -f docker-compose.prod.backend.yml config >/dev/null && echo prod-backend OK
docker compose -f docker-compose.prod.frontend.yml config >/dev/null && echo prod-frontend OK
```
Expected: `dev OK`, `staging OK`, `prod-backend OK`, `prod-frontend OK`.

- [ ] **Step 5: Commit**

```bash
git add CLAUDE.md .env.example
git commit -m "docs: staging/production runbook for split frontend-backend deploy

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Note per l'esecuzione

- I Task 2, 3, 7 richiedono un Docker funzionante con accesso a internet (pull immagini base). Il push effettivo su GHCR (Task 7) è manuale e fuori dall'esecuzione automatica del piano: lo script è verificato solo per sintassi + build locale.
- I domini (`api.contrade.goldenhourai.it`, `contrade.goldenhourai.it`) e il namespace GHCR (`goldenhourai`) sono i valori concordati; se cambiano, aggiornare le label Traefik nei Task 5/6 e `REGISTRY` nel Task 7.
- Ordine consigliato: 1 → 2 → 3 → 4 → 5 → 6 → 7 → 8. I Task 5/6/8 dipendono dai nomi immagine/env introdotti prima.
