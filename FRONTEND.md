# FRONTEND.md — Specifica Frontend: Contrade Casa

Questo documento descrive in dettaglio cosa deve contenere il frontend del servizio
"Contrade Casa". Il frontend consumerà un'API REST (vedere sezione API Contract).
Tecnologia: Next.js 14 (App Router) + Tailwind CSS.

---

## Rotte / Pagine

| Route | Pagina |
|---|---|
| `/` | Homepage = pagina di ricerca e lista annunci |
| `/annuncio/[id]` | Dettaglio singolo annuncio |

---

## Pagina 1: Homepage / Ricerca (`/`)

### Layout generale
- Header fisso: logo del servizio + eventuale nome contrada (white-label)
- Sezione filtri (sidebar su desktop, drawer/modal su mobile)
- Griglia di risultati
- Footer minimale

### Barra filtri

Tutti i filtri aggiornano i risultati in modo reattivo (query string aggiornata,
fetch nuovo, no page reload).

**Filtro Contrada** (prioritario, visivamente prominente):
- Multi-select dropdown con le 17 contrade ufficiali + "Tutte le contrade"
- Ordinate per Terzo: Terzo di Città → Terzo di San Martino → Terzo di Camollia
- Ogni opzione mostra il nome della contrada + conteggio annunci disponibili
  es: "Aquila (12)"
- Se una contrada ha 0 annunci: mostrare comunque ma in grigio/disabilitata
- Lista contrade ufficiali (17):
  - Terzo di Città: Aquila, Chiocciola, Onda, Pantera, Selva, Tartuca
  - Terzo di San Martino: Civetta, Leocorno, Nicchio, Torre, Valdimontone
  - Terzo di Camollia: Bruco, Drago, Giraffa, Istrice, Lupa, Oca

**Filtro Tipo**:
- Radio o segmented control: Vendita / Affitto / Tutti
- Default: Tutti

**Filtro Prezzo** (EUR):
- Due input numerici: "Da €" e "A €"
- Per affitto: valori tipici 300–2.000 €/mese
- Per vendita: valori tipici 50.000–1.000.000 €

**Filtro Dimensione** (mq):
- Due input numerici: "Da mq" e "A mq"
- Tipici: 30–300 mq

**Filtro Camere**:
- Select/buttons: Qualsiasi / 1+ / 2+ / 3+ / 4+

**Filtro Bagni**:
- Select/buttons: Qualsiasi / 1+ / 2+

**Filtro Piano**:
- Select: Qualsiasi / Terra / 1–3 / 4+ / Ultimo piano

**Sort**:
- Dropdown: Più recenti / Prezzo crescente / Prezzo decrescente / Dimensione

**Reset filtri**: bottone "Cancella filtri" che resetta tutto tranne "Tipo"

### Griglia risultati

- Desktop: 3 colonne
- Tablet (768px): 2 colonne
- Mobile: 1 colonna
- Ogni card è un `<a>` che porta a `/annuncio/[id]`
- Se risultati = 0: empty state con messaggio "Nessun annuncio trovato in questa
  contrada con questi criteri. Prova a modificare i filtri."
- Contatore risultati in alto: "124 annunci trovati"
- Paginazione in fondo: Previous / 1 2 3 ... N / Next
  oppure "Carica altri" (infinite scroll) — a scelta implementativa

### Listing Card

Ogni card mostra:
- **Immagine principale** (lazy loaded, aspect ratio 16:9, placeholder se assente)
- **Badge Contrada**: pill colorata in alto a sinistra sull'immagine
  - Colore unico per contrada (definire una palette di 17 colori distinti)
  - Testo: nome contrada, es: "Aquila"
  - Se `contrada_confidence = 'uncertain'`: aggiungere icona ⚠ e tooltip
    "Zona di confine tra più contrade"
- **Badge Fonte**: piccolo badge in basso a destra sull'immagine
  - "Immobiliare.it" o "Idealista"
- **Prezzo**: testo grande e in grassetto
  - Vendita: "€ 195.000"
  - Affitto: "€ 850/mese"
- **Specs**: icone inline con valori
  - superficie (es: "85 mq")
  - camere (es: "3 camere")
  - bagni (es: "2 bagni")
  - piano se disponibile (es: "2° piano")
- **Indirizzo**: max 1 riga, testo troncato, es: "Via di Salicotto, 12"
- **Data**: "Visto 2 giorni fa" (relativa a `scraped_at`)

---

## Pagina 2: Dettaglio Annuncio (`/annuncio/[id]`)

### Layout
- Back link: "← Torna alla ricerca" (mantiene i filtri precedenti via history)
- Galleria immagini: carousel/slider full-width, max 10 immagini
  - Se 0 immagini: placeholder con icona casa
- Sezione info principale (sotto la galleria)
- CTA principale (sempre visibile su mobile: sticky bottom bar)

### Sezione info principale

**Header:**
- Badge Contrada (come nella card, ma più grande)
- Titolo annuncio
- Indirizzo completo
- Badge fonte: "Fonte: Immobiliare.it" / "Fonte: Idealista"

**Prezzo** (molto prominente):
- Vendita: "€ 195.000"
- Affitto: "€ 850 / mese"
- Se disponibile: prezzo al mq (es: "€ 2.294/mq")

**Grid stats** (4 box affiancati):
- Superficie: X mq
- Camere: X
- Bagni: X
- Piano: X° / X° (es: "2° / 5°"), oppure "N.D." se non disponibile

**Descrizione**:
- Testo completo dell'annuncio (dal portale sorgente)
- Espandibile se molto lungo ("Leggi di più")

**Caratteristiche** (se disponibili dal portale):
- Lista di pill/badge: Ascensore, Balcone, Box auto, Cantina, Giardino, etc.
  Derivate dal campo `features` JSONB

**CTA — UNICA CALL TO ACTION:**
- Bottone primario, grande, colore prominente
- Testo: "Vedi annuncio su Immobiliare.it" (o "...su Idealista")
- Link: `source_url` dell'annuncio, apre in `_blank`
- Nota disclaimer piccola sotto: "Sarai reindirizzato al portale originale"
- Su mobile: sticky bottom bar con questo bottone
- NON ci sono form di contatto, NON ci sono bottoni di acquisto/affitto

**Info scraping** (in piccolo, in fondo):
- "Rilevato per la prima volta il [data]"
- "Ultimo aggiornamento: [data]"

---

## Componenti Riusabili

| Componente | Descrizione |
|---|---|
| `ContradaBadge` | Pill colorata con nome contrada, opzionale warning di confine |
| `ListingCard` | Card per la griglia risultati |
| `FilterSidebar` | Pannello filtri completo (desktop sidebar, mobile drawer) |
| `ImageGallery` | Carousel immagini per la pagina dettaglio |
| `PriceDisplay` | Formattazione prezzo (vendita vs affitto) |
| `SpecsBar` | Icone superficie/camere/bagni/piano |
| `Pagination` | Controlli pagina |
| `EmptyState` | Stato vuoto con messaggio contestuale |
| `SourceBadge` | Badge Immobiliare.it / Idealista |

---

## API Contract

Il backend espone le seguenti route su `/api/v1/`.

### GET /api/v1/listings

Query params:

| Param | Tipo | Note |
|---|---|---|
| `contrada` | string | Lista separata da virgola, es: `Aquila,Onda` |
| `tipo` | `vendita` \| `affitto` | Omesso = entrambi |
| `prezzo_min` | int | EUR |
| `prezzo_max` | int | EUR |
| `size_min` | int | mq |
| `size_max` | int | mq |
| `rooms_min` | int | |
| `bathrooms_min` | int | |
| `floor_min` | int | 0 = terra |
| `source` | `immobiliare` \| `idealista` | |
| `sort` | `newest` \| `price_asc` \| `price_desc` \| `size_asc` | Default: `newest` |
| `page` | int | Default: 1 |
| `per_page` | int | Default: 24, max: 48 |

Response:
```json
{
  "listings": [
    {
      "id": "uuid",
      "source": "immobiliare",
      "source_url": "https://www.immobiliare.it/annunci/...",
      "listing_type": "vendita",
      "title": "Appartamento in Via di Salicotto",
      "price": 195000,
      "price_per_sqm": 2294,
      "size": 85,
      "rooms": 3,
      "bathrooms": 2,
      "floor": 2,
      "floor_total": 5,
      "address_raw": "Via di Salicotto, 12, Siena",
      "street_name": "Via di Salicotto",
      "civic_number": 12,
      "contrada": "Selva",
      "contrada_confidence": "certain",
      "images": ["https://..."],
      "features": ["ascensore", "balcone"],
      "scraped_at": "2026-05-12T10:00:00Z",
      "first_seen_at": "2026-05-10T08:00:00Z"
    }
  ],
  "total": 124,
  "page": 1,
  "per_page": 24,
  "total_pages": 6
}
```

### GET /api/v1/listings/{id}

Come sopra ma oggetto singolo con campo aggiuntivo `description` (testo completo).

### GET /api/v1/contrade

```json
[
  { "name": "Aquila", "terzo": "Terzo di Città", "count": 12 },
  { "name": "Chiocciola", "terzo": "Terzo di Città", "count": 7 },
  { "name": "Onda", "terzo": "Terzo di Città", "count": 5 }
]
```

---

## Note UX / Design

- **Mobile first**: la maggior parte degli utenti accede da smartphone
- **Contrada come identità**: il badge contrada deve essere visivamente forte, non un
  dettaglio secondario — è la ragione per cui gli utenti usano questo sito
- **Handoff chiaro**: il CTA di rimando al portale sorgente deve essere ovvio;
  non creare confusione su chi gestisce l'annuncio
- **Fiducia dati**: quando `contrada_confidence = 'uncertain'`, mostrare sempre
  il warning ⚠ per non ingannare l'utente su zone di confine
- **No auth**: il frontend è pubblico, nessun login richiesto
- **i18n**: solo italiano
