# CODEBASE.md — Casa in Contrada

Documentazione top-down del codice: si parte dalla visione d'insieme e si scende
progressivamente fino al dettaglio di basso livello di ogni modulo. L'obiettivo è
dare una conoscenza sufficiente a modificare e manipolare il codice — in
particolare per l'integrazione del login SSO con l'app esistente (vedi l'ultima
sezione, che è una guida operativa dedicata).

---

## 1. Che cos'è

**Casa in Contrada** è un motore di ricerca immobiliare per Siena, filtrato per
le 17 contrade storiche. Il flusso end-to-end:

1. Due scraper esterni (attori **Apify**) raccolgono gli annunci da
   Immobiliare.it e Idealista per il centro storico di Siena.
2. Il backend normalizza ogni annuncio, risolve l'indirizzo grezzo con un LLM
   (OpenRouter), lo mappa su una contrada tramite regole CSV via→contrada,
   traduce le descrizioni in italiano, scarica le foto in locale e calcola un
   punteggio di qualità.
3. Tutto finisce in PostgreSQL (upsert su `external_id + source`).
4. Una SPA React (prototipo statico, senza build step) interroga l'API REST e
   mostra gli annunci filtrabili per contrada, tipo, prezzo, ecc.
5. L'unica CTA sull'annuncio è il link al portale originale: nessuna
   intermediazione, nessun form di contatto.

Non c'è scheduler interno: lo scraping parte solo a richiesta (CLI, endpoint
admin, o cron sull'host).

---

## 2. Mappa del repository

```
backend/                  FastAPI (Python 3.12, async SQLAlchemy, Poetry)
  app/
    main.py               Factory dell'app: middleware, router, mount /media
    core/
      config.py           Settings (pydantic-settings, legge .env)
      security.py         ★ Chokepoint auth: require_admin, require_user, is_authorized
    api/
      listings.py         GET /listings, GET /listings/{id}
      contrade.py         GET /contrade (17 contrade + conteggi)
      admin.py            POST /admin/scraping/trigger, GET /admin/scraping/runs
    db/
      database.py         Engine async, session factory, get_db()
      models.py           Listing, ScrapingRun, 2 tabelle di cache LLM
    matching/
      contrada_matcher.py Regole CSV via→contrada (cuore del dominio)
      address_resolver.py Risoluzione indirizzi via LLM + cache Postgres
      description_translator.py  Traduzioni via LLM + cache Postgres
      openrouter_client.py       Wrapper HTTP OpenRouter (prompt inclusi)
    scraping/
      runner.py           Orchestratore di un ciclo completo di scraping
      apify_client.py     Wrapper REST Apify (run actor → poll → dataset)
      normalizer.py       Payload actor → dict comune (3 formati diversi)
      image_cache.py      Download foto a ingest, serve da /media
      quality_score.py    Punteggio statico 0-100 per il sort "best"
      cli.py              python -m app.scraping.cli --source all
      backfill.py         Backfill one-off (floors, images)
      recompute_contrada.py  Ricalcolo matching su righe esistenti
  alembic/versions/       Migrazioni 0001→0006 (auto-applicate all'avvio)
  tests/                  79 test pytest (unit, senza DB)
frontend/                 SPA statica React (JSX compilato in-browser da Babel)
data/vie_contrade.csv     Regole via→contrada (fonte di verità del matching)
nginx/                    nginx.conf (dev/staging) + nginx.frontend.conf (prod FE)
docker-compose*.yml       4 target: dev, staging, prod backend, prod frontend
scripts/publish-images.sh Build & push immagini GHCR
docs/superpowers/         Storico di spec e piani di design (riferimento)
```

---

## 3. Architettura runtime e deployment

### 3.1 I quattro target

| Target | File compose | Topologia |
|---|---|---|
| **dev** | `docker-compose.yml` | postgres + backend + nginx (statico + proxy `/api` e `/media`), porta host `3300:80` |
| **staging** | `docker-compose.staging.yml` | identico a dev ma senza porta pubblicata: Traefik instrada `contrade.goldenhourai.it` → nginx:80 (rete `traefik-public`) |
| **prod backend** | `docker-compose.prod.backend.yml` | postgres + backend (immagine GHCR); Traefik instrada `api.contrade.goldenhourai.it` **direttamente su uvicorn:8000** (nessun nginx) |
| **prod frontend** | `docker-compose.prod.frontend.yml` | solo nginx statico (immagine GHCR), su una macchina di un altro team |

Punti chiave:

- **Dev e staging condividono `nginx/nginx.conf`** (listen 80 nel container). Se
  si cambia la porta interna senza aggiornare entrambi i compose, staging va in
  502 (già successo: commit `8aab226`, fix `7fcde39`).
- **In produzione frontend e backend sono su macchine separate** → il browser fa
  chiamate cross-origin: `CORS_ORIGINS` del backend deve includere l'origine del
  frontend.
- Il frontend scopre l'URL dell'API da `config.js`: in dev/staging il file è
  servito com'è (`API_BASE: ""` = same-origin, quindi passa dal proxy nginx); in
  prod l'entrypoint del container (`frontend/docker-entrypoint-config.sh`) lo
  **rigenera all'avvio** dall'env var `API_BASE_URL`.
- Le macchine prod non clonano il repo: ricevono compose + `.env` e tirano le
  immagini da GHCR (`scripts/publish-images.sh`, tag = git short SHA + `latest`).
- Staging è dietro **Cloudflare**: cache lunga su `.js/.css`, nessuna su `.jsx`.
  Per questo ogni asset in `index.html` ha un token `?v=YYYYMMDDx` da bumpare a
  ogni deploy frontend, altrimenti asset sfasati crashano l'app.
- Le migrazioni Alembic girano automaticamente all'avvio del backend (CMD del
  Dockerfile: `alembic upgrade head && uvicorn ...`).

### 3.2 Flusso di una richiesta (dev/staging)

```
Browser → nginx:80
  /api/*   → proxy → backend:8000 (FastAPI)
  /media/* → proxy → backend:8000 (StaticFiles sul volume media_data)
  /*       → file statici frontend (try_files → index.html per l'SPA routing)
```

In prod il proxy non esiste: il browser chiama direttamente
`api.contrade.goldenhourai.it` (API e /media) e la macchina frontend serve solo
statici.

---

## 4. Backend

### 4.1 Avvio: `app/main.py`

`create_app()` costruisce l'app FastAPI:

1. Registra i MIME type delle immagini (`webp`/`avif` mancano nel DB mimetypes
   delle immagini slim → StaticFiles li servirebbe come non-immagine).
2. Monta `CORSMiddleware` con le origini da `settings.cors_origins_list`.
3. Include i router con **il gate auth a livello di router**:
   ```python
   user_gate = [Depends(require_user)]
   app.include_router(listings.router, prefix="/api/v1", dependencies=user_gate)
   app.include_router(contrade.router, prefix="/api/v1", dependencies=user_gate)
   app.include_router(admin.router,    prefix="/api/v1")   # ha già require_admin suo
   ```
4. Espone `GET /api/v1/health` (volutamente **fuori** dal gate: serve ai
   healthcheck).
5. Middleware `media_auth`: applica lo stesso gate a `/media/*` (i mount
   StaticFiles non accettano `dependencies`, quindi si passa dal middleware).
6. Monta `StaticFiles` su `settings.media_url_prefix` (`/media`) →
   `settings.media_root` (`/app/media`, volume Docker `media_data`).

L'istanza esportata è `app = create_app()` (uvicorn punta a `app.main:app`).

### 4.2 Configurazione: `app/core/config.py`

`Settings(BaseSettings)` legge `.env` (extra ignorati). Campi principali:

| Campo | Default | Uso |
|---|---|---|
| `postgres_*` | postgres/5432/contrade_casa/contrade/changeme | composti in `database_url` (property, driver `postgresql+asyncpg`) |
| `apify_api_token` | "" | obbligatorio per lo scraping |
| `openrouter_api_key` | "" | se vuoto, LLM saltato (si tiene il parsing regex) |
| `openrouter_model_primary/fallback/paid_fallback` | modelli free + 1 paid | catena di fallback LLM |
| `openrouter_batch_size` / `translation_batch_size` | 20 / 8 | item per richiesta LLM |
| `openrouter_requests_per_minute` / `max_concurrency` | 20 / 12 | throttling del *lancio* richieste |
| `secret_key` | changeme | Bearer admin |
| `auth_enabled` | **False** | gate utente (vedi 4.3) |
| `cors_origins` | localhost:3000 | property `cors_origins_list` fa lo split |
| `media_root` / `media_url_prefix` | /app/media, /media | cache immagini |

`settings` è un singleton a livello di modulo — nei test si monkeypatcha
direttamente (`monkeypatch.setattr(settings, "auth_enabled", True)`).

### 4.3 Sicurezza: `app/core/security.py` ★

Tutta l'autenticazione converge in questo modulo. Tre simboli:

- **`require_admin`** — dependency per `/admin/*`: Bearer token confrontato con
  `settings.secret_key` in tempo costante (`secrets.compare_digest`). Già
  operativo.
- **`is_authorized(request) -> bool`** — **l'unico punto da implementare per
  l'SSO**. Oggi ritorna sempre `False` (fail-closed). Dovrà validare la sessione
  emessa dopo il login SSO, leggendo le credenziali **sia** dall'header
  `Authorization` (chiamate `fetch()` della SPA) **sia** da un cookie (le
  richieste `<img>` verso `/media` non portano header).
- **`require_user(request)`** — dependency agganciata a livello di router su
  `/listings` e `/contrade` (e via middleware su `/media`): no-op se
  `settings.auth_enabled` è `False`, altrimenti 401 con `WWW-Authenticate:
  Bearer` se `is_authorized` fallisce.

Proprietà del design: **nessuna route conosce l'auth**. Accendere la protezione
= implementare `is_authorized` + `AUTH_ENABLED=true` nell'`.env`. Spegnere =
flag a false. I test in `tests/test_auth.py` fissano questo contratto (flag off
→ tutto pubblico; flag on → 401 su listings/contrade/media, `/health` pubblico,
admin invariato).

### 4.4 API: `app/api/`

Tutte le route sotto `/api/v1`.

**`listings.py`**

- `GET /listings` — ricerca paginata. Query params:
  - `contrada` (nomi separati da virgola), `tipo` (`vendita|affitto`),
    `prezzo_min/max`, `size_min/max`, `rooms_min`, `bathrooms_min`,
    `floor_min/max`, `source` (`immobiliare|idealista`),
    `sort` (`best`*default*`|newest|price_asc|price_desc|size_asc`),
    `page` (≥1), `per_page` (1-48, default 24).
  - Filtro base sempre attivo: `is_active IS TRUE`.
  - Il filtro `contrada` matcha `Listing.contrada IN (...)` **oppure**
    `Listing.contrada_candidates && (...)` (overlap array Postgres): un annuncio
    conteso appare sotto *ogni* contrada candidata.
  - Sort `best` = `quality_score` statico + bonus freschezza calcolato in SQL a
    query time: `20 * max(0, 1 - età_giorni/60)` su `first_seen_at` (decadimento
    lineare a 0 in 60 giorni), tie-break `scraped_at DESC`.
  - Risposta: `{listings: [...], total, page, per_page, total_pages}`. La forma
    del singolo item è `_listing_to_dict()` (id stringa, date ISO, array mai
    null); la `description` è inclusa **solo** nel dettaglio.
- `GET /listings/{id}` — singolo annuncio attivo o 404. Include `description`.

**`contrade.py`**

- `GET /contrade?tipo=` — ritorna le 17 contrade **sempre tutte, in ordine
  fisso** (lista hard-coded `_CONTRADE_ORDERED` con i tre Terzi) con
  `{name, terzo, count}`. Il conteggio somma: annunci con `contrada` assegnata +
  annunci in cui la contrada compare in `contrada_candidates` (via
  `unnest`). `tipo` filtra i conteggi ma non la lista.

**`admin.py`** — router con `dependencies=[Depends(require_admin)]`:

- `POST /scraping/trigger` — body `{"source": "all|immobiliare|idealista"}`
  (modello pydantic `TriggerRequest`; valore invalido → 422). Lancia
  `run_scraping` in un `asyncio.Task` fire-and-forget (riferimento trattenuto in
  `_background_tasks` per evitare la GC del task) e risponde subito
  `{"status": "started", "sources": [...]}`.
- `GET /scraping/runs` — ultime 50 righe di `scraping_runs`.

### 4.5 Database: `app/db/`

`database.py`: engine async globale + `AsyncSessionLocal` (session factory,
`expire_on_commit=False`) + `get_db()` (dependency FastAPI che yield-a una
sessione). La pipeline di scraping non usa `get_db` ma apre sessioni proprie da
`AsyncSessionLocal`.

`models.py` — 4 tabelle:

**`listings`** (una riga per annuncio esterno; unicità `external_id + source`):

| Gruppo | Colonne | Note |
|---|---|---|
| Identità | `id` (UUID pk), `external_id`, `source` (enum), `source_url`, `listing_type` (enum vendita/affitto) | |
| Dati annuncio | `title`, `description`, `price`, `price_per_sqm`, `size`, `rooms`, `bathrooms`, `floor`, `floor_total` | `floor`: 0 = piano terra, negativi = interrati |
| Indirizzo | `address_raw`, `street_name`, `civic_number`, `civic_letter` | street/civic = output LLM o regex |
| Matching | `contrada`, `contrada_confidence` (enum certain/probable/uncertain/none), `contrada_candidates` (ARRAY, default `{}`), `address_resolved_via` ("llm"/"regex") | `contrada` e `candidates` mutuamente esclusivi per costruzione |
| Qualità | `quality_score` (Float, nullable) | vedi §5.6 |
| Geo | `lat`, `lng` | Numeric(9,6), non usati dal frontend |
| Media/raw | `images` (JSONB, path `/media/...`), `features` (JSONB, label italiane), `raw_data` (JSONB payload originale) | `raw_data` permette re-normalizzazioni offline |
| Ciclo di vita | `scraped_at`, `first_seen_at` (server_default now), `updated_at` (onupdate), `is_active` | `is_active=false` quando sparisce dalla fonte |

Indici parziali (`WHERE is_active`) su contrada, listing_type, price + indice su
is_active.

**`address_normalization_cache`** — cache LLM indirizzi, chiave
`address_raw_hash` (sha256 di lower/strip). Righe con tutti i campi null =
"l'LLM ha guardato e non ha trovato una via" (risultato legittimo, cacheato).

**`description_translation_cache`** — cache LLM traduzioni, chiave `text_hash`.

**`scraping_runs`** — log di ogni ciclo: `status`
(running/completed/failed), contatori found/new/updated/deactivated,
`error_message`.

Migrazioni (`backend/alembic/versions/`, ordine 0001→0006): schema iniziale,
cache indirizzi, `address_resolved_via`, cache traduzioni,
`contrada_candidates`, `quality_score`. Dopo il primo deploy con la 0006 va
popolato `quality_score` (backfill `python -m app.scraping.quality_score` o un
ciclo di scraping), altrimenti il sort "best" degrada a "più recenti".

---

## 5. Pipeline dati (scraping)

Entry point: `runner.run_scraping(source)` — un ciclo completo per una fonte.
In ordine:

### 5.1 Fetch: `apify_client.py`

`ApifyClient.scrape(actor_id, input)` = `run_actor` (POST) → `wait_for_run`
(poll ogni 15 s, timeout 1 h) → `get_dataset_items` (paginato a 1000). Attori:

- `p9QZzUdBCGXMDuKad` (memo23/immobiliare-scraper)
- `oJTRDX4iyfR3erNnv` (dz_omar/idealista-scraper-api), con `detailMode: true`

Gli input (URL di ricerca Siena centro storico, vendita + affitto, maxItems)
stanno in `runner._ACTOR_INPUT`. **Non fidarsi delle doc pubbliche degli attori
per i nomi campo**: ispezionare un item live (dump di riferimento in
`data/scrapes/`, git-ignorati).

### 5.2 Normalizzazione: `normalizer.py`

`NORMALIZERS[source](raw) -> dict | None` (None = item non valido, scartato).
Tre formati distinti:

- **`normalize_immobiliare`** — legge dall'oggetto convenience `_enhanced`
  (listingUrl, priceAmount, surfaceSqm, photoUrls, amenities...). Tipo contratto
  da `contractType` ("rent" → affitto).
- **`normalize_idealista`** — *dispatch sulla forma del payload*: se c'è
  `moreCharacteristics` è un item detail-mode → `_normalize_idealista_detail`;
  altrimenti ramo search-mode (tenuto per i `raw_data` storici e come rollback).
  Nel ramo search l'`address` è in realtà il titolo ("4 room flat in Via X, ...")
  → regex toglie il prefisso fino a " in ". Feature: dict di flag camelCase →
  label italiane (`_IDEALISTA_FEATURE_LABELS`, fallback umanizzato).
- **`_normalize_idealista_detail`** — payload detail-mode: immagini full-res
  (~1500px vs cover 480×360), via reale in `ubication.title` (ripulita da
  CAP-al-posto-del-civico e suffisso "Nn"), descrizione nativa italiana in
  `propertyComment`, caratteristiche in `moreCharacteristics`. Costa ~2.5× per
  item.

Helper condivisi: `_safe_int`, `_parse_floor` (codici piano IT/ES: T/R/A/bj/en →
0, S/ss/st → -1, stringhe multi-piano → primo token), `_extract_civic` /
`_extract_street` (il civico è cercato **dopo una virgola** così "Via 24
Maggio" non si tronca; civico > 999 = CAP camuffato → scartato). Ogni item esce
con lo stesso dict pronto per l'upsert, incluso un primo match contrada
regex-based.

### 5.3 Risoluzione indirizzi LLM: `matching/address_resolver.py`

`resolve_addresses(db, addresses)` → `{address_raw: {street_name, civic_number,
civic_letter} | None}`:

1. Dedup + hash; lookup in `address_normalization_cache`.
2. Cache miss → batch da `openrouter_batch_size` al LLM. Concorrenza: un lancio
   ogni `60/requests_per_minute` secondi, max `openrouter_max_concurrency` in
   volo (i modelli free hanno latenze di 60-115 s, quindi si throttla il *lancio*,
   non si serializza). Commit della cache **per batch**, così un run interrotto
   non perde il lavoro già fatto.
3. `None` = né cache né LLM → il chiamante tiene il parsing regex del
   normalizer. Un risultato con campi tutti null è invece un "no street"
   confermato e cacheato.

`openrouter_client.py` contiene i due prompt di sistema (estrazione indirizzi e
traduzione), il formato JSON `{"results": [{"i": ..., ...}]}` con indici che
possono mancare (mai fabbricati), e la catena primary → fallback free → paid
fallback che **non solleva mai**: `({}, None)` se falliscono tutti e tre.

### 5.4 Traduzione descrizioni: `matching/description_translator.py`

Stessa identica architettura del resolver (cache `description_translation_cache`,
batch più piccoli perché i testi sono lunghi). Prompt: se già in italiano
ritorna il testo **invariato**, altrimenti traduce preservando ogni dettaglio.

### 5.5 Ri-matching contrada (nel runner)

Per ogni item normalizzato, se l'LLM ha risolto l'indirizzo:

- street o civico presenti → `matcher.match_extracted(street, civic)`;
- LLM "confidently no street" → si azzerano street/civic e si prova
  `_try_zone_match`: le etichette di zona di idealista ("Duprè - Piazza del
  Mercato") sono a volte veri toponimi del CSV. Ogni segmento separato da " - "
  viene matchato; risultato **cappato a "uncertain"** (una zona è un indizio,
  non un indirizzo); segmenti in disaccordo → nessuna contrada ma
  `candidates` popolati.

Cache miss LLM totale → si tengono i campi regex del normalizer
(`address_resolved_via = "regex"`). Poi il titolo viene ricostruito:
`"{tipo}, {n} locali, {mq} m² · {via|contrada}"`.

### 5.6 Persistenza e post-processing (nel runner)

- **Cache immagini** (`image_cache.py`): ogni URL → sha256 di scheme+host+path
  (la firma scaduta sta nella query → chiave stabile), download (2 tentativi,
  semaforo a 8, scrittura atomica via `.tmp` + `os.replace`), path
  `/media/{source}/{hash}.{ext}` con estensione dal Content-Type. Già in cache →
  riuso senza download. I fallimenti non bloccano mai il run.
- **Upsert**: `INSERT ... ON CONFLICT (external_id, source) DO UPDATE` con
  `RETURNING (xmax = 0)` per distinguere insert da update (`first_seen_at` non è
  distinguibile perché il default scatta anche su insert).
- **Deactivation**: annunci della fonte con `scraped_at` più vecchio di 48 h →
  `is_active = false`. **Guardia anti-scrape-parziale**: se il run ha trovato
  meno della metà degli attivi correnti (`_should_skip_deactivation`), si salta
  (un actor flaky una volta ha riportato 64 item su ~350 attivi e ne aveva
  disattivati 284 validi).
- **Quality score** (`quality_score.py`): ricalcolato per **tutti** gli attivi di
  entrambe le fonti (la mediana €/mq dipende dall'intero dataset). 0-100:
  confidenza contrada (25: certain 25 / probable 18 / uncertain 10 / none 0) +
  completezza (40: foto min(n,8)/8·18, descrizione ≥200 char +10, size/rooms/
  bathrooms/floor +3 l'uno) + competitività prezzo vs mediana €/mq dello stesso
  listing_type (35: piena ≤0.8×mediana, neutra 17 a 1.0×, 0 da 1.3×; senza
  prezzo → neutra). La freschezza NON è qui: si somma a query time (§4.4).
  Il ricalcolo non può mai far fallire il run (try/except largo).
- **Purge media**: file in `/media` non più referenziati da nessun `images` →
  cancellati.
- **Chiusura run**: riga `scraping_runs` aggiornata (completed/failed +
  contatori). Su eccezione: status failed + `error_message`, poi re-raise.

### 5.7 Strumenti operativi

- `cli.py` — `python -m app.scraping.cli --source all|immobiliare|idealista`
  (dentro il container; exit code 1 se una fonte fallisce). È il target del cron.
- `backfill.py` — `python -m app.scraping.backfill floors|images`: ri-parsa i
  piani dai `raw_data` / scarica in cache immagini con URL ancora http. Idempotenti.
- `recompute_contrada.py` — ricalcola matching su tutte le righe esistenti senza
  Apify/LLM (usa i campi già salvati). Da lanciare dopo modifiche a
  matcher/CSV che devono retro-agire sui dati esistenti.
- `quality_score.py` come modulo main — backfill del punteggio.

---

## 6. Contrada matching: `matching/contrada_matcher.py`

Il cuore del dominio. `get_matcher()` (cached `@lru_cache`) carica
`data/vie_contrade.csv` (in Docker `/app/data/vie_contrade.csv`; fallback
locale relativo al modulo) una volta per processo → **modifiche al CSV
richiedono restart** (o ciclo di scraping nuovo processo CLI).

**Formato CSV** (320 righe): `name, tipo, civici, contrada, terzo, note`. La
colonna `civici` codifica la regola per riga:

- `tutti` / vuoto / `—` → tutta la via
- `pari` / `dispari` → solo civici pari/dispari
- `N–M` (+ opzionale `pari|dispari`) → range di civici
- `Confine (più contrade)` → confine conteso
- `Fuori le Mura` / `extra moenia` → fuori dalle mura: nessuna contrada
- altro testo libero ("lato sx salendo") → regola non parsabile (`other`)

**Normalizzazione testo** (`_normalize`): unidecode + lowercase + mappa
abbreviazioni (`_ABBR_MAP`: "p.za"→piazza, "s."→"san " — attenzione: i
placeholder "s.n.c."/"nn" vanno strippati *prima*, ordine delle regex
significativo), punti residui → spazi.

**Scala di lookup in `match_extracted(street, civic)`** (si ferma al primo
match):

1. `name_normalized` esatto;
2. senza articolo (`_drop_article`: "via di pantaneto" ≡ "via pantaneto");
3. `name_bare` (anche il tipo-via strippato: "banchi di sopra"); il tipo
   "porta" NON viene mai strippato ("Porta Tufi" ≠ "Strada dei Tufi");
4. cognome-only: "Via Duprè" → match sull'ultima parola del nome CSV, solo se
   univoco;
5. fuzzy: `contains` sulla stringa normalizzata.

**Risoluzione regole** sui candidati trovati:

- tutte le righe sono `Confine` → `uncertain` senza candidates (ramo storico);
- range numerici *sovrapposti* tra righe → reinterpretati come pari/dispari
  impliciti (es. Via Casato di Sotto "2-88"/"1-59"); range disgiunti restano
  letterali (Piazzetta Bonelli "1-2"/"3-5");
- prima regola che matcha il civico → `certain`;
- extra moenia → `none` (fuori dalle 17 contrade, non un'incertezza);
- un solo candidato non-Confine senza regola parsabile → `uncertain` con
  `candidates=[quella]`;
- più contrade possibili → `uncertain` con `candidates` ordinati.

`MatchResult(contrada, confidence, terzo, candidates)`: invariante —
`contrada` è None ogni volta che `candidates` è non-vuoto.

`match(address)` = `_extract_street_and_civic` (regex sul primo segmento
prima della virgola + eventuale segmento numerico successivo; le etichette di
zona DOPO la via sono ignorate perché producevano falsi match ad alta
confidenza) + `match_extracted`.

---

## 7. Frontend: `frontend/`

Prototipo SPA **senza build step**: React 18 UMD (build production, con SRI) +
Babel standalone che compila i `.jsx` in-browser. Il piano a lungo termine è
Next.js 14 + Tailwind (spec in `FRONTEND.md`); questo prototipo è comunque ciò
che gira in staging/prod oggi. Caricamento (ordine significativo, tutti con
token `?v=`):

1. `config.js` — `window.__CONFIG__.API_BASE` ("" = same-origin; rigenerato in
   prod dall'entrypoint Docker).
2. `data.js` — costanti + layer API:
   - `window.CONTRADE`: le 17 contrade con colori araldici ufficiali (campo,
     testo, `colors` di campo, `trim` per le bordature) raggruppate per Terzo;
   - `window.mediaUrl(v)`: risolve i path `/media/...` contro l'host API (serve
     nello split prod cross-origin) e appende `?v=MEDIA_CACHE_VERSION`;
   - `window.API`: `fetchListings(filtri)`, `fetchListing(id)`,
     `fetchContrade(tipo)` — mappano i filtri UI sui query param dell'API
     (`floor_lo/hi` 0..5 → `floor_min/max`, 5 = "4°+" senza tetto).
3. `components.jsx` — componenti stateless esposti su `window`: formatter,
   `PlaceholderImage` (SVG a righe deterministico via seed), `Icon`,
   `ContradaSwatch`/`ContradaBadge` (due colori di campo in diagonale + anello
   del colore trim; caso "Zona di Confine" per gli uncertain), `SourceBadge`,
   `PriceDisplay`, `SpecsBar`, `EmptyState`, `Pagination`.
4. `filters.jsx` — `DEFAULT_FILTERS`, `FLOOR_LABELS`, `FloorRangeSlider`
   (doppio range input sovrapposto), `FilterSidebar` (segmented tipo,
   checkbox contrade per Terzo con conteggi e disable a count 0, range prezzo/
   mq, pill camere/bagni, slider piano). Su mobile la stessa sidebar vive in un
   drawer.
5. `app.jsx` — router e pagine:
   - **Router History API**: `/` → HomePage, `/annuncio/<id>` → DetailPage;
     `navigate()` pusha e dispatcha popstate; link legacy `/#/annuncio/x`
     normalizzati al load. Funziona perché nginx fa `try_files ... /index.html`.
   - **HomePage**: stato filtri persistito in `sessionStorage`
     (`casaincontrada:filters` + `casaincontrada:page`, così il back dal
     dettaglio ripristina filtri e pagina); debounce 350 ms sui filtri; fetch
     conteggi contrade al cambio `tipo`; skeleton di loading; chips dei filtri
     attivi rimovibili.
   - **DetailPage**: gallery 5 foto + lightbox (frecce, tastiera, swipe touch),
     badge contrada con avviso "Zona di confine" (elenca i `contrada_candidates`
     se ≥2), stats grid, descrizione collassabile, features, date di
     tracciamento, CTA verso il portale originale (unica azione).
   - `ListingImage`: img reale con `referrerPolicy="no-referrer"` (i portali
     bloccano l'hotlinking by Referer) e fallback a `PlaceholderImage` su errore.

`media-url.test.js` è un mini-test node (`node frontend/media-url.test.js`) per
la logica di `mediaUrl`.

**Regola operativa**: qualsiasi modifica a un asset del frontend deve bumpare il
token `?v=` in `index.html` (Cloudflare su staging cachea `.js/.css` ma non
`.jsx` → asset sfasati = crash).

---

## 8. Test: `backend/tests/`

79 test pytest, tutti unit (nessun DB richiesto — le route che toccherebbero il
DB si testano con `TestClient(..., raise_server_exceptions=False)`):

| File | Copre |
|---|---|
| `test_contrada_matcher.py` | scala di lookup, regole civici, casi limite reali del CSV |
| `test_normalizer.py` | i tre formati payload, parsing piani/civici, feature label |
| `test_runner_zone_match.py` | `_try_zone_match` (segmenti, disaccordi, cap a uncertain) |
| `test_image_cache.py` | chiave stabile, estensioni, retry, purge |
| `test_media_serving.py` | mount /media, MIME webp/avif su immagini slim |
| `test_quality_score.py` | punti confidenza/completezza/prezzo, mediana |
| `test_auth.py` | contratto del gate auth (vedi §4.3) |

Esecuzione: `cd backend && python -m pytest` (host con deps) oppure
`docker compose exec backend python -m pytest`.

---

## 9. Guida: integrare il login SSO

Il login sarà in SSO con un'app esistente: l'utente si autentica là, e questa
app ne accetta l'identità. Tutto il lavoro lato-codice è già convogliato in un
punto; questa è la mappa operativa.

### Cosa esiste già

- `backend/app/core/security.py` — chokepoint. `require_user` è già agganciato a
  `/listings` e `/contrade` (router-level, in `main.py`) e a `/media`
  (middleware `media_auth` in `main.py`). Con `AUTH_ENABLED=false` è tutto
  no-op; con `true` è tutto 401 finché `is_authorized` ritorna False.
- `AUTH_ENABLED` in `config.py` / `.env.example`.
- `tests/test_auth.py` fissa il contratto attuale.

### Passi per l'integrazione

1. **Capire cosa espone l'app esistente come IdP**: un flusso OIDC/OAuth2
   (authorize + callback con code), un SAML, o semplicemente un token/cookie di
   sessione già emesso da quell'app da validare via introspezione. I passi sotto
   valgono per tutti i casi; cambia solo *come* si verifica l'identità.
2. **Router SSO** (nuovo, es. `app/api/auth.py`), montato in `main.py` **senza**
   `user_gate` (deve essere raggiungibile da non autenticati), sotto
   `/api/v1/auth/*`:
   - `GET /auth/login` → redirect verso l'IdP (con `state`/`nonce` se OIDC);
   - `GET /auth/callback` → verifica la risposta dell'IdP (scambio code→token,
     validazione firma/issuer/audience se JWT) e **emette una sessione propria**
     dell'app — la scelta più semplice compatibile con `/media` è un cookie
     HttpOnly (token opaco in una tabella `sessions`, o JWT firmato con
     `SECRET_KEY`), poi redirect alla SPA;
   - eventuale `POST /auth/logout`.
   In alternativa, se le due app condividono il dominio e l'app esistente emette
   già un cookie/JWT leggibile, si può saltare il giro di redirect e validare
   direttamente quel token: in quel caso il punto 2 si riduce quasi a zero.
3. **Implementare `is_authorized(request)`** in `security.py`: leggere il token
   dal cookie **e** in fallback dall'header `Authorization`, validarlo
   (firma/scadenza/lookup sessione — oppure introspezione verso l'app SSO, ma
   meglio una sessione locale per non pagare una chiamata remota a ogni
   richiesta). È l'unica funzione da toccare: gate API e gate media la usano
   entrambi.
4. **Frontend**: su 401 da `apiFetch` (`data.js`) → redirect a
   `/api/v1/auth/login`. Con il cookie HttpOnly le `fetch()` same-origin
   funzionano da sole; in prod cross-origin servono `credentials: 'include'` in
   `apiFetch` (e `allow_credentials` è già attivo nel CORSMiddleware; il cookie
   dovrà avere `SameSite=None; Secure`).
5. **Accendere** `AUTH_ENABLED=true` negli `.env` degli ambienti protetti.
   `/health` resta pubblico per i healthcheck; `/admin/*` resta su Bearer
   `SECRET_KEY` (valutare se unificarlo in seguito).
6. **Test**: estendere `test_auth.py` con un `is_authorized` reale (sessione
   valida → 200, scaduta/assente → 401), sia su una route API sia su `/media`.

### Attenzioni specifiche di questo stack

- **`/media` e i tag `<img>`**: non inviano `Authorization` → l'auth delle
  immagini funziona *solo* via cookie. In prod split (frontend e API su domini
  diversi) il cookie deve essere cross-site (`SameSite=None; Secure`) e i tag
  `<img>` devono avere `crossorigin="use-credentials"` **oppure** si serve
  /media dallo stesso dominio del frontend via proxy. Da decidere al momento
  dell'integrazione.
- **Cloudflare davanti a staging**: non cachare risposte autenticate; le
  risposte 401 su /media non sono un problema, ma verificare le page rule se si
  aggiunge caching.
- Il **CORS** in prod è già cross-origin: l'origine frontend deve stare in
  `CORS_ORIGINS`, e con i cookie `allow_origins` non può mai essere `*` (oggi
  non lo è).
