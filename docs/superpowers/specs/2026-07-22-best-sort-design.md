# Ordinamento "Migliori" (best) — Design

**Data:** 2026-07-22
**Stato:** approvato

## Obiettivo

Aggiungere l'opzione di ordinamento "Migliori" alle ricerche di annunci e renderla il default, come sui portali immobiliari (Immobiliare.it "Rilevanza", Idealista "Più rilevanti"). L'ordinamento combina un punteggio di qualità statico, calcolato all'ingestion, con un bonus di freschezza calcolato a query-time.

## Architettura

Approccio ibrido:

- **Statico (ingestion):** una colonna `listings.quality_score` (0–100) precalcolata a fine ciclo di scraping, che combina confidenza contrada, completezza dell'annuncio e competitività del prezzo. La mediana del prezzo/mq si calcola una volta per ciclo invece che a ogni richiesta.
- **Dinamico (query-time):** un bonus di freschezza (0–20) derivato da `first_seen_at`, sommato in SQL nell'`ORDER BY`.

## Componenti

### 1. Migrazione `0006_listing_quality_score`

- Aggiunge `listings.quality_score` (`Float`, nullable).
- `NULL` = non ancora calcolato; in ordinamento finisce in fondo (`NULLS LAST`).
- Nessun backfill nella migrazione: lo esegue il ricalcolo (vedi §3).

### 2. Modulo `backend/app/scraping/quality_score.py`

Funzione pura di score (0–100) con tre componenti:

**Confidenza contrada — peso 40**

| `contrada_confidence` | punti |
|---|---|
| `certain` | 40 |
| `probable` | 28 |
| `uncertain` (con `contrada_candidates`) | 16 |
| `none` | 0 |

**Completezza — peso 35**

- Foto: `min(n, 8) / 8 × 15` punti.
- Descrizione presente e non striminzita (≥ 200 caratteri): 8 punti.
- `size`, `rooms`, `bathrooms`, `floor` valorizzati: 3 punti ciascuno (12 totali).

**Prezzo competitivo — peso 25**

- Rapporto `r = price_per_sqm / mediana(price_per_sqm)`, con mediana calcolata sugli annunci **attivi dello stesso `listing_type`** (vendita e affitto hanno mediane separate).
- `r ≤ 0.8` → 25 punti; `r = 1.0` → ~12; `r ≥ 1.3` → 0; interpolazione lineare tra i punti di controllo.
- `price_per_sqm` mancante (o mediana non calcolabile) → 12 punti (neutro).

### 3. Ricalcolo a fine `run_scraping`

- Non per-item durante l'upsert: la mediana dipende dall'intero dataset e ogni run ingerisce una sola source.
- A fine ciclo (dopo la deattivazione 48h) un passo unico ricalcola `quality_score` per **tutti** gli annunci attivi di entrambe le source, così lo score resta coerente quando la mediana si sposta.
- La stessa funzione di ricalcolo è esposta come comando standalone (`python -m app.scraping.quality_score`) per il backfill iniziale degli annunci già in DB; in alternativa basta attendere la prima ingestion post-deploy.

### 4. API — `backend/app/api/listings.py`

- Il parametro `sort` accetta il nuovo valore `best` e il default passa da `newest` a `best`:
  `pattern="^(best|newest|price_asc|price_desc|size_asc)$"`, `default="best"`.
- Ordinamento per `best` (unica espressione SQL, nessuna subquery):

  ```
  quality_score + 20 × freschezza   DESC, NULLS LAST
  tie-break: scraped_at DESC
  ```

  dove la freschezza è lineare su `first_seen_at`: bonus pieno (20) ad annuncio appena apparso, decade linearmente a 0 in 60 giorni, poi resta 0.

- **Nota di compatibilità:** il default cambia anche per l'API pubblica — `GET /listings` senza `sort` risponde ordinato per "Migliori". Il frontend non ne è toccato perché passa sempre `sort` esplicito.

### 5. Frontend — `frontend/app.jsx` + `frontend/filters.jsx`

- Nuova `<option value="best">Migliori</option>` in cima al select "Ordina" (`app.jsx`).
- Default `sort: 'best'` in `filters.jsx` (oggi `'newest'`).

## Gestione errori

- Score mancante (`quality_score IS NULL`): l'annuncio resta visibile ma in fondo all'ordinamento "Migliori".
- Mediana non calcolabile (nessun annuncio attivo con `price_per_sqm` per quel `listing_type`): componente prezzo neutra (12) per tutti.
- Il ricalcolo non deve far fallire il ciclo di scraping: errori loggati, run comunque completato.

## Test

- Unit test sulla funzione di score pura: annuncio completo/`certain` (score massimo), annuncio scarno/`none` (score minimo), interpolazione prezzo ai punti di controllo, neutralità con `price_per_sqm` mancante, mediane separate per tipo.
- Test API (se esiste un harness per le route): `sort=best` ordina per score+freschezza con `NULLS LAST`, e il default senza `sort` è `best`.

## Fuori scope

- Promozione a pagamento / boost manuali.
- Ricalcolo schedulato dello score al di fuori dei cicli di scraping (la freschezza è già dinamica; il resto cambia solo con un'ingestion).
- Indice su `quality_score` (dataset di centinaia di righe, non serve).
