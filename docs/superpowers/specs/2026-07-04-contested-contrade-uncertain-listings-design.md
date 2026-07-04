# Contrade contese per annunci "uncertain" — Design

## Problema

Quando un annuncio ha `contrada_confidence = 'uncertain'`, il frontend mostra correttamente
il testo di avviso ("Zona di confine tra più contrade...") ma:

1. Non mostra **quali** contrade sono in competizione (es. Drago e Bruco), e l'annuncio non
   compare filtrando per nessuna delle due — perché il matcher, appena rileva ambiguità,
   scarta i nomi delle contrade candidate e salva `contrada = NULL`.
2. Il tag "Incerto" non è coerente: se il matcher riesce comunque a risolvere un singolo nome
   di contrada (es. tramite zone-match su un'etichetta di zona), il badge mostra solo il nome
   della contrada con un'iconcina di warning, senza l'etichetta "Incerto".

## Scope

Copre **tutti** i casi di ambiguità reale prodotti oggi dal matching, non solo un futuro campo
esplicito "Confine" nel CSV (che al momento non è popolato in `data/vie_contrade.csv`):

- `ContradaMatcher.match_extracted`: fallback finale quando più righe CSV candidate per la
  stessa via hanno contrade diverse e nessuna regola sul civico distingue (riga 388 attuale).
- `ContradaMatcher.match_extracted`: singola riga candidata ma regola sul lato civico non
  parsabile (branch `rule_type == "other"`, righe 381-385 attuali) — oggi scarta l'unico nome
  di contrada trovato.
- `runner._try_zone_match`: quando i segmenti di un'etichetta di zona indicano contrade
  diverse, oggi scarta tutti i nomi trovati.
- Il ramo `border_rows` esistente (righe CSV marcate "Confine" nella colonna Contrada) resta
  invariato: nessun dato lo esercita oggi e non c'è un secondo nome derivabile da lì.

## Modello dati

Nuova colonna su `listings`:

```
contrada_candidates: ARRAY(String), NOT NULL DEFAULT '{}'
```

Migrazione Alembic `0005_listing_contrada_candidates.py` (prossima nella sequenza dopo `0004`).

Contiene i nomi delle contrade contese quando il match è ambiguo tra 2+ contrade. Non viene
popolata quando `contrada` è già risolto con certezza, né nel caso "zone-match con un solo
nome trovato" (lì `contrada` stesso porta già quel nome, non serve duplicarlo).

## Matcher (`backend/app/matching/contrada_matcher.py`)

`MatchResult` guadagna un campo:

```python
candidates: list[str] = field(default_factory=list)
```

Popolamento:

- Fallback finale ambiguo (oggi riga 388): `candidates` = nomi distinti delle contrade
  candidate non-border, escludendo le righe "extra moenia".
- Branch `rule_type == "other"` (righe 381-385): `candidates = [row["contrada"]]` — l'unico
  nome noto, invece di scartarlo.
- Branch `border_rows` (righe 320-323): invariato, `candidates = []` (nessun dato da derivare
  oggi).

## `backend/app/scraping/runner.py`

`_try_zone_match`: quando i segmenti trovano contrade diverse (oggi ritorna
`MatchResult(contrada=None, confidence="uncertain", terzo=terzo)` scartando tutto),
popolare `candidates` con l'insieme delle contrade reali trovate, escludendo il sentinel
`"__AMBIGUOUS__"`.

Il campo `n["contrada_candidates"]` viene propagato nel dict normalizzato e incluso
nell'upsert (`insert(...).values(...)` e nel blocco `set_={...}` dell'`on_conflict_do_update`),
seguendo lo stesso pattern di `contrada` / `contrada_confidence`.

## API

`backend/app/api/listings.py`:

- `_listing_to_dict` include `"contrada_candidates": row.contrada_candidates or []`.
- Filtro `GET /listings?contrada=`: un annuncio matcha se il nome è in `Listing.contrada`
  **oppure** presente in `Listing.contrada_candidates` (operatore Postgres array `&&`/`overlap`).

`backend/app/api/contrade.py`:

- I conteggi per contrada includono anche gli annunci dove la contrada compare tra i
  `contrada_candidates` (via `func.unnest`), sommati ai conteggi diretti su `Listing.contrada`.

## Frontend

`frontend/components.jsx` — `ContradaBadge`:

- Quando `confidence === 'uncertain'`, il badge mostra sempre l'etichetta **"Incerto"**
  accanto al nome (se noto) o da sola (se `contrada` è null) — es. `"Istrice · Incerto"` o
  `"Incerto"`. Sostituisce il comportamento attuale dove il nome contrada con sola iconcina
  di warning non menzionava mai "Incerto".
- Non vengono introdotti badge multipli per-contrada-contesa: un solo badge "Incerto" anche
  quando ci sono 2+ `contrada_candidates`.

`frontend/app.jsx` — box di avviso nel dettaglio annuncio (`contrada_confidence === 'uncertain'`):

- Se `listing.contrada_candidates` ha 2+ elementi, il testo elenca i nomi, es.
  *"Zona di confine tra **Drago** e **Bruco**. L'attribuzione è basata sull'indirizzo ma
  potrebbe non essere precisa."*
- Se vuoto (0 o 1 elemento — incluso il caso "contrada singola incerta"), resta il testo
  generico attuale ("Zona di confine tra più contrade...").

## Fuori scope

- Non si introduce una tabella di join `listing_contrada`; l'array column è sufficiente per
  il volume di dati e la query pattern attuale.
- Non si modifica `data/vie_contrade.csv` per aggiungere righe "Confine" esplicite: il branch
  esiste già e resta invariato.
- Nessun cambiamento alla logica di risoluzione indirizzo LLM (`address_resolver.py`,
  `openrouter_client.py`).
