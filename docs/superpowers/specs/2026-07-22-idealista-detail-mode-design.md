# Idealista detailMode — Design

**Data:** 2026-07-22
**Stato:** approvato

## Obiettivo

Passare lo scraping idealista alla modalità `detailMode: true` dell'actor `dz_omar/idealista-scraper-api` per ottenere immagini a risoluzione piena (1500px invece delle copertine 480×360, causa delle foto sgranate), indirizzi più precisi e descrizioni italiane native.

## Contesto verificato (dump reali in `data/scrapes/`)

- Search mode: immagini 480×360 WebP, URL CDN firmati e opachi → non manipolabili.
- Detail mode: immagini 1500×1000 con `width`/`height` nei metadati; payload con schema completamente diverso; costo ~2.5× per annuncio (~0,78 $ vs ~0,31 $ per ciclo completo, trascurabile).
- `propertyId` (detail) == `propertyCode` (search), verificato 10/10 → `external_id` stabile, l'upsert aggiorna le righe esistenti senza duplicarle.
- `desiredResults` minimo 10 (vincolo dell'actor; il runner usa 400).

## Componenti

### 1. Normalizer — `backend/app/scraping/normalizer.py`

`normalize_idealista(raw)` diventa un **dispatcher per shape**: se il payload contiene `moreCharacteristics` (shape detail) delega a `_normalize_idealista_detail(raw)`, altrimenti esegue la logica search-mode esistente (immutata, per compatibilità con `raw_data` storici e un eventuale rollback del flag).

Mapping detail:

| Campo | Sorgente |
|---|---|
| `external_id` | `str(propertyId or adid)` |
| `source_url` | `https://www.idealista.it/immobile/{external_id}/` (detailWebLink porta utm junk) |
| `listing_type` | `operation == "rent"` → affitto, altrimenti vendita |
| `title` | `_idealista_type_it(detailedType.typology)` o `extendedPropertyType` |
| `description` | `propertyComment` (italiano nativo) |
| `price` | `price` o `priceInfo.amount` |
| `size` | `moreCharacteristics.constructedArea` |
| `price_per_sqm` | calcolato `price // size` |
| `rooms` / `bathrooms` | `moreCharacteristics.roomNumber` / `bathNumber` |
| `floor` | `_parse_floor(moreCharacteristics.floor)` |
| `floor_total` | `None` |
| `address_raw` | `ubication.title` ripulito (vedi sotto) |
| `street_name`/`civic_*` | helper esistenti sull'address ripulito |
| `lat` / `lng` | `ubication.latitude` / `longitude` |
| `images` | `multimedia.images[].url`, cap 10 (full-res; `image_cache` le scarica come oggi) |
| `features` | mapping booleani `moreCharacteristics` (vedi sotto) |

**Pulizia `ubication.title`:** casi reali osservati — `"Via di Calzoleria, 24"` (ok), `"Via di Calzoleria, 53100"` (CAP scambiato per civico → un "civico" > 999 va scartato), `"San Francesco Nn"` (suffisso "Nn" = nessun numero → strip), `"Quattro cantoni"` (località secca, ok).

**Feature detail** (stesso vocabolario italiano di immobiliare): `lift`→ascensore, `garden`→giardino, `swimmingPool`→piscina, `boxroom`→cantina, `isPenthouse`→attico, `isDuplex`→duplex, `isInTopFloor`→ultimo piano, `housingFurnitures == "furnished"`→arredato. Chiavi assenti nel payload = feature assente. (Il detail non espone AC/terrazzo/doppi servizi visti nel search-mode: accettato, il set è comunque più ricco di prima grazie a lift/garden/boxroom presenti su ogni annuncio.)

### 2. Runner — `backend/app/scraping/runner.py`

`_ACTOR_INPUT["idealista"]` guadagna `"detailMode": True`. Nessun altro cambio: la pipeline (resolve LLM, matcher, upsert, image cache) è già agnostica.

### 3. Docs

CLAUDE.md: aggiornare la nota sulla pipeline idealista (detail mode, immagini full-res, schema payload diverso → vedere i dump in `data/scrapes/`).

## Test

- Unit test su `_normalize_idealista_detail` con item sintetici derivati dal sample reale: mapping completo, pulizia address (CAP, "Nn", località secca), features booleane, `price_per_sqm` calcolato, dispatch per shape (payload search continua a passare dalla vecchia logica).
- Verifica e2e: ciclo reale `--source idealista` nel container dev → immagini ≥1200px, feature italiane, external_id stabili (update, non insert).

## Fuori scope

- Rimozione della logica search-mode (resta come fallback).
- Uso di `translatedTexts`/`comments` multilingua.
- Cambi al normalizer immobiliare.
