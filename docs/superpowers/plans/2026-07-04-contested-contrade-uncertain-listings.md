# Contested Contrade for Uncertain Listings Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** When a listing's contrada match is `uncertain`, surface which contrade are contested (e.g. Drago vs Bruco), make the listing filterable under all of them, and always show an explicit "Incerto" label on its badge.

**Architecture:** Add a `contrada_candidates` array column to `listings`. Populate it in the three matcher/runner code paths that currently discard contested contrada names when returning an `uncertain` result. Extend the listings API to filter/count on this array in addition to the existing single `contrada` column. Update the frontend badge and detail-page warning to use it.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy async, Alembic, pandas (matcher), Postgres `ARRAY` column, vanilla React (in-browser Babel, no build step) for frontend.

## Global Constraints

- Spec source: `docs/superpowers/specs/2026-07-04-contested-contrade-uncertain-listings-design.md`
- Only the three identified matcher/runner paths populate `contrada_candidates`; the CSV-driven `border_rows` ("Confine") branch stays untouched (`candidates = []`), since no CSV data exercises it today.
- No new join table — `contrada_candidates` is a plain Postgres array column on `listings`.
- Frontend badge shows one generic "Incerto" label (never per-contested-contrada badges), always alongside the contrada name when known.
- No changes to `data/vie_contrade.csv`, `address_resolver.py`, or `openrouter_client.py`.

---

### Task 1: DB migration + model column

**Files:**
- Create: `backend/alembic/versions/0005_listing_contrada_candidates.py`
- Modify: `backend/app/db/models.py:1-59` (imports + `Listing` class)

**Interfaces:**
- Produces: `Listing.contrada_candidates: list[str]` (Python attribute, maps to Postgres `text[]`, defaults to `[]`), used by Task 3 (runner upsert) and Task 4 (API).

- [ ] **Step 1: Write the migration**

Create `backend/alembic/versions/0005_listing_contrada_candidates.py`:

```python
"""Track contested contrade for uncertain listings

Revision ID: 0005
Revises: 0004
Create Date: 2026-07-04
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: Union[str, None] = "0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "listings",
        sa.Column(
            "contrada_candidates",
            sa.ARRAY(sa.String()),
            nullable=False,
            server_default="{}",
        ),
    )


def downgrade() -> None:
    op.drop_column("listings", "contrada_candidates")
```

- [ ] **Step 2: Update the SQLAlchemy model**

In `backend/app/db/models.py`, add `ARRAY` to the existing postgresql-dialect import (line 16):

```python
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
```

Add the column to `Listing` right after `address_resolved_via` (currently line 52):

```python
    contrada_candidates: Mapped[list[str]] = mapped_column(
        ARRAY(String), nullable=False, default=list, server_default="{}"
    )
```

- [ ] **Step 3: Verify the migration applies cleanly**

Run (requires the Postgres container from `docker-compose.yml` to be up — start it if needed with `docker compose up -d postgres`):

```bash
docker compose run --rm backend alembic upgrade head
```

Expected: migration `0005` applies with no errors; `docker compose exec postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c '\d listings'` shows a `contrada_candidates` column of type `text[]` with default `'{}'::text[]`.

- [ ] **Step 4: Commit**

```bash
git add backend/alembic/versions/0005_listing_contrada_candidates.py backend/app/db/models.py
git commit -m "Add contrada_candidates array column to listings"
```

---

### Task 2: Matcher populates contested contrade candidates

**Files:**
- Modify: `backend/app/matching/contrada_matcher.py:1-19` (imports), `:56-60` (`MatchResult`), `:378-388` (final fallback), `:381-386` (`other` rule branch)
- Test: `backend/tests/test_contrada_matcher.py` (new)

**Interfaces:**
- Produces: `MatchResult.candidates: list[str]` (new field, default `[]`), populated whenever `confidence == "uncertain"` and more than zero contested names are knowable. Consumed by Task 3 (`runner.py` reads `match.candidates`).

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/test_contrada_matcher.py`:

```python
from pathlib import Path

import pytest

from app.matching.contrada_matcher import ContradaMatcher

_CSV_HEADER = (
    "Nome Corretto della Via/Piazza/Vicolo,Tipologia,Civici / Lato,Contrada,"
    "Terzo,\"Note (confini, ambiguità, prossimità mura)\"\n"
)


def _write_csv(tmp_path: Path, rows: list[str]) -> Path:
    csv_path = tmp_path / "vie_contrade.csv"
    csv_path.write_text(_CSV_HEADER + "\n".join(rows) + "\n", encoding="utf-8")
    return csv_path


def test_ambiguous_civic_rule_returns_all_contested_contrade(tmp_path):
    # Two rows for the same street, both with an unparsable civic/side rule
    # ("lato sx salendo") — neither the loop's civic-matching nor the
    # single-candidate shortcut can resolve which one applies.
    csv_path = _write_csv(tmp_path, [
        "Via Confusa,Via,lato sx salendo,Drago,Terzo di Camollia,",
        "Via Confusa,Via,lato sx salendo,Bruco,Terzo di Camollia,",
    ])
    matcher = ContradaMatcher(csv_path)

    result = matcher.match_extracted("Via Confusa", 4)

    assert result.contrada is None
    assert result.confidence == "uncertain"
    assert sorted(result.candidates) == ["Bruco", "Drago"]


def test_single_candidate_with_unparsable_rule_returns_that_one_contrada(tmp_path):
    csv_path = _write_csv(tmp_path, [
        "Via Incerta,Via,lato sx salendo,Selva,Terzo di Città,",
    ])
    matcher = ContradaMatcher(csv_path)

    result = matcher.match_extracted("Via Incerta", 7)

    assert result.contrada is None
    assert result.confidence == "uncertain"
    assert result.candidates == ["Selva"]


def test_certain_match_has_no_candidates(tmp_path):
    csv_path = _write_csv(tmp_path, [
        "Via Sicura,Via,tutti,Onda,Terzo di Città,",
    ])
    matcher = ContradaMatcher(csv_path)

    result = matcher.match_extracted("Via Sicura", 1)

    assert result.contrada == "Onda"
    assert result.confidence == "certain"
    assert result.candidates == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && poetry run pytest tests/test_contrada_matcher.py -v`
Expected: `test_ambiguous_civic_rule_returns_all_contested_contrade` and
`test_single_candidate_with_unparsable_rule_returns_that_one_contrada` FAIL with
`AttributeError: 'MatchResult' object has no attribute 'candidates'`.
`test_certain_match_has_no_candidates` also FAILS for the same reason.

- [ ] **Step 3: Add the `candidates` field to `MatchResult`**

In `backend/app/matching/contrada_matcher.py`, change the import on line 14:

```python
from dataclasses import dataclass, field
```

Change the `MatchResult` dataclass (currently lines 56-60):

```python
@dataclass(frozen=True)
class MatchResult:
    contrada: str | None
    confidence: str  # certain | probable | uncertain | none
    terzo: str | None = None
    candidates: list[str] = field(default_factory=list)
```

- [ ] **Step 4: Populate `candidates` in the two branches that discard it today**

In `ContradaMatcher.match_extracted`, the `other` rule-type branch (currently):

```python
            if rule_type == "other":
                # Civic/side rule couldn't be parsed (e.g. "lato sx salendo") — the
                # street is genuinely split between contrade and we can't tell which
                # side this address is on, so don't guess.
                return MatchResult(contrada=None, confidence="uncertain", terzo=row["terzo"])
```

becomes:

```python
            if rule_type == "other":
                # Civic/side rule couldn't be parsed (e.g. "lato sx salendo") — the
                # street is genuinely split between contrade and we can't tell which
                # side this address is on, so don't guess, but the one contrada we
                # do know about is worth surfacing as a contested candidate.
                return MatchResult(
                    contrada=None,
                    confidence="uncertain",
                    terzo=row["terzo"],
                    candidates=[row["contrada"]],
                )
```

The final fallback (currently):

```python
        return MatchResult(contrada=None, confidence="uncertain")
```

becomes:

```python
        contested = sorted(non_border["contrada"].unique().tolist())
        return MatchResult(contrada=None, confidence="uncertain", candidates=contested)
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd backend && poetry run pytest tests/test_contrada_matcher.py -v`
Expected: all 3 tests PASS.

- [ ] **Step 6: Commit**

```bash
git add backend/app/matching/contrada_matcher.py backend/tests/test_contrada_matcher.py
git commit -m "Track contested contrade candidates in ambiguous matcher results"
```

---

### Task 3: `normalizer.py` + `runner.py` propagate candidates through to the upsert

**Files:**
- Modify: `backend/app/scraping/normalizer.py:93-96` (`normalize_immobiliare`), `:126-128` (its return dict), `:170-173` (`normalize_idealista`), `:200-202` (its return dict)
- Modify: `backend/app/scraping/runner.py:29-66` (`_try_zone_match`), `:134-177` (normalization loop), `:179-217` (upsert)
- Test: `backend/tests/test_runner_zone_match.py` (new)

**Interfaces:**
- Consumes: `MatchResult.candidates` (Task 2), `Listing.contrada_candidates` (Task 1).
- Produces: `n["contrada_candidates"]` key on every normalized item dict, included in the `Listing` insert/upsert.

**Important:** `normalizer.py` already runs its own regex-based `matcher.match(address_raw)`
call to produce a baseline `contrada`/`contrada_confidence` (lines 93-96 and 170-173) —
today it discards `match.candidates` the same way the matcher itself used to. `runner.py`'s
"LLM cache miss, kept the regex-derived fields" branch (the final `else` in the
normalization loop) relies on whatever `normalizer.py` already put in `n[...]` and doesn't
touch `contrada`/`contrada_confidence` at all — so `contrada_candidates` must follow the
same rule: set once in `normalizer.py`, left alone by that branch in `runner.py`.

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_runner_zone_match.py`:

```python
from pathlib import Path

from app.matching.contrada_matcher import ContradaMatcher
from app.scraping.runner import _try_zone_match

_CSV_HEADER = (
    "Nome Corretto della Via/Piazza/Vicolo,Tipologia,Civici / Lato,Contrada,"
    "Terzo,\"Note (confini, ambiguità, prossimità mura)\"\n"
)


def _write_csv(tmp_path: Path, rows: list[str]) -> Path:
    csv_path = tmp_path / "vie_contrade.csv"
    csv_path.write_text(_CSV_HEADER + "\n".join(rows) + "\n", encoding="utf-8")
    return csv_path


def test_disagreeing_zone_segments_return_all_contested_contrade(tmp_path):
    csv_path = _write_csv(tmp_path, [
        "Piazza Uno,Piazza,tutti,Drago,Terzo di Camollia,",
        "Piazza Due,Piazza,tutti,Bruco,Terzo di Camollia,",
    ])
    matcher = ContradaMatcher(csv_path)

    result = _try_zone_match("Piazza Uno - Piazza Due, Siena", matcher)

    assert result is not None
    assert result.contrada is None
    assert result.confidence == "uncertain"
    assert sorted(result.candidates) == ["Bruco", "Drago"]


def test_single_agreeing_zone_segment_has_no_candidates_list(tmp_path):
    csv_path = _write_csv(tmp_path, [
        "Piazza Uno,Piazza,tutti,Drago,Terzo di Camollia,",
    ])
    matcher = ContradaMatcher(csv_path)

    result = _try_zone_match("Piazza Uno, Siena", matcher)

    assert result is not None
    assert result.contrada == "Drago"
    assert result.confidence == "uncertain"
    assert result.candidates == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && poetry run pytest tests/test_runner_zone_match.py -v`
Expected: `test_disagreeing_zone_segments_return_all_contested_contrade` FAILS —
`result.candidates` is `[]` instead of `["Bruco", "Drago"]` (current code returns
`MatchResult(contrada=None, confidence="uncertain", terzo=terzo)` with no candidates).
`test_single_agreeing_zone_segment_has_no_candidates_list` PASSES already (no
code change needed for that path, it's here as a regression guard).

- [ ] **Step 3: Make `normalizer.py` keep the baseline regex match's candidates**

In `backend/app/scraping/normalizer.py`, in `normalize_immobiliare` (currently lines
93-96):

```python
    matcher = get_matcher()
    match = matcher.match(address_raw) if address_raw else None
    contrada = match.contrada if match else None
    confidence = match.confidence if match else "none"
```

add one line:

```python
    matcher = get_matcher()
    match = matcher.match(address_raw) if address_raw else None
    contrada = match.contrada if match else None
    confidence = match.confidence if match else "none"
    contrada_candidates = match.candidates if match else []
```

and in its return dict (currently lines 126-128):

```python
        "contrada": contrada,
        "contrada_confidence": confidence,
        "lat": enhanced.get("latitude"),
```

add the new key:

```python
        "contrada": contrada,
        "contrada_confidence": confidence,
        "contrada_candidates": contrada_candidates,
        "lat": enhanced.get("latitude"),
```

Make the identical two edits in `normalize_idealista` (currently lines 170-173 and
200-202 respectively — same variable names, same pattern).

- [ ] **Step 4: Update `_try_zone_match` to keep the contested names**

In `backend/app/scraping/runner.py`, change the final return of `_try_zone_match`
(currently):

```python
    if not found_contrade:
        return None
    if len(found_contrade) == 1 and "__AMBIGUOUS__" not in found_contrade:
        return MatchResult(contrada=next(iter(found_contrade)), confidence="uncertain", terzo=terzo)
    return MatchResult(contrada=None, confidence="uncertain", terzo=terzo)
```

to:

```python
    if not found_contrade:
        return None
    if len(found_contrade) == 1 and "__AMBIGUOUS__" not in found_contrade:
        return MatchResult(contrada=next(iter(found_contrade)), confidence="uncertain", terzo=terzo)
    contested = sorted(c for c in found_contrade if c != "__AMBIGUOUS__")
    return MatchResult(contrada=None, confidence="uncertain", terzo=terzo, candidates=contested)
```

- [ ] **Step 5: Run test to verify it passes**

Run: `cd backend && poetry run pytest tests/test_runner_zone_match.py -v`
Expected: both tests PASS.

- [ ] **Step 6: Propagate `contrada_candidates` through the normalization loop**

In `backend/app/scraping/runner.py`, inside the `for n in normalized_items:` loop
(currently lines 142-177), every branch that sets `n["contrada"]` must also set
`n["contrada_candidates"]`. The full updated loop body:

```python
        matcher = get_matcher()
        for n in normalized_items:
            resolved = address_map.get(n.get("address_raw"))
            if resolved is not None:
                if resolved["street_name"] or resolved["civic_number"] is not None:
                    match = matcher.match_extracted(resolved["street_name"], resolved["civic_number"])
                    n["street_name"] = resolved["street_name"]
                    n["civic_number"] = resolved["civic_number"]
                    n["civic_letter"] = resolved["civic_letter"]
                    n["contrada"] = match.contrada
                    n["contrada_confidence"] = match.confidence
                    n["contrada_candidates"] = match.candidates
                else:
                    # LLM confidently found no real street (address hidden by
                    # the portal). Honor that rather than silently keeping
                    # normalize()'s regex-derived guess — but first try
                    # matching the raw zone/district label itself against
                    # the CSV, since it's sometimes a real place name.
                    n["street_name"] = None
                    n["civic_number"] = None
                    n["civic_letter"] = None
                    zone_match = _try_zone_match(n.get("address_raw") or "", matcher)
                    if zone_match:
                        n["contrada"] = zone_match.contrada
                        n["contrada_confidence"] = zone_match.confidence
                        n["contrada_candidates"] = zone_match.candidates
                    else:
                        n["contrada"] = None
                        n["contrada_confidence"] = "none"
                        n["contrada_candidates"] = []
                n["address_resolved_via"] = "llm"
            else:
                # LLM cache miss and the LLM couldn't resolve it either — kept
                # normalize()'s regex-derived fields, `contrada_candidates`
                # included (set by normalizer.py in Step 3 above), so don't
                # touch it here.
                n["address_resolved_via"] = "regex"
```

- [ ] **Step 7: Include the column in the upsert**

In the same file, the `insert(Listing).values(...)` / `on_conflict_do_update` block
(currently lines 179-217) — add `"contrada_candidates"` to the `set_={...}` dict,
right after `"contrada_confidence"`:

```python
                        set_={
                            "title": normalized["title"],
                            "description": normalized["description"],
                            "price": normalized["price"],
                            "price_per_sqm": normalized["price_per_sqm"],
                            "is_active": True,
                            "scraped_at": normalized["scraped_at"],
                            "updated_at": normalized["scraped_at"],
                            "images": normalized["images"],
                            "raw_data": normalized["raw_data"],
                            "address_raw": normalized["address_raw"],
                            "street_name": normalized["street_name"],
                            "civic_number": normalized["civic_number"],
                            "civic_letter": normalized["civic_letter"],
                            "contrada": normalized["contrada"],
                            "contrada_confidence": normalized["contrada_confidence"],
                            "contrada_candidates": normalized["contrada_candidates"],
                            "address_resolved_via": normalized["address_resolved_via"],
                        },
```

(No change needed to the `insert(Listing).values(id=..., **normalized)` call itself —
it already forwards every key present in `normalized`, and `normalized["contrada_candidates"]`
is now always set, either by Step 3 (`normalizer.py`, regex-fallback path) or Step 6
(`runner.py`, LLM-resolved path) above.)

- [ ] **Step 8: Run the full matcher/runner test suite**

Run: `cd backend && poetry run pytest tests/ -v`
Expected: all tests PASS (5 total: 3 from Task 2, 2 from this task).

- [ ] **Step 9: Commit**

```bash
git add backend/app/scraping/normalizer.py backend/app/scraping/runner.py backend/tests/test_runner_zone_match.py
git commit -m "Propagate contested contrada candidates through the scraping pipeline"
```

---

### Task 4: `GET /listings` — response field + filter on contested candidates

**Files:**
- Modify: `backend/app/api/listings.py:14-40` (`_listing_to_dict`), `:60-64` (contrada filter)

**Interfaces:**
- Consumes: `Listing.contrada_candidates` (Task 1).
- Produces: `contrada_candidates: list[str]` key in every listing JSON object; `GET /listings?contrada=X` now also matches listings where `X` is only in `contrada_candidates`.

- [ ] **Step 1: Add the field to the response dict**

In `backend/app/api/listings.py`, in `_listing_to_dict` (currently lines 14-40), add
the new key right after `"contrada_confidence"`:

```python
        "contrada": row.contrada,
        "contrada_confidence": row.contrada_confidence,
        "contrada_candidates": row.contrada_candidates or [],
```

- [ ] **Step 2: Extend the contrada filter to match on contested candidates**

In `backend/app/api/listings.py`, change the contrada filter (currently lines 62-64):

```python
    if contrada:
        contrade_list = [c.strip() for c in contrada.split(",") if c.strip()]
        stmt = stmt.where(Listing.contrada.in_(contrade_list))
```

to:

```python
    if contrada:
        contrade_list = [c.strip() for c in contrada.split(",") if c.strip()]
        stmt = stmt.where(
            Listing.contrada.in_(contrade_list)
            | Listing.contrada_candidates.overlap(contrade_list)
        )
```

This uses SQLAlchemy's `ARRAY.overlap()` (Postgres `&&` operator), already available
on the `contrada_candidates` column via the `ARRAY(String)` type from Task 1 — no new
import needed.

- [ ] **Step 3: Manually verify against a running stack**

This project has no existing async-DB test harness (no `conftest.py`, no test
database fixtures) — building one is out of scope for this feature, so this step is
manual instead of an automated integration test. With the stack from Task 1 Step 3
still up:

```bash
docker compose exec postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "
INSERT INTO listings (id, external_id, source, source_url, listing_type,
  address_raw, contrada, contrada_confidence, contrada_candidates,
  scraped_at, is_active)
VALUES (gen_random_uuid(), 'test-contested-1', 'immobiliare', 'https://example.com/1',
  'vendita', 'Via Confusa 4, Siena', NULL, 'uncertain', ARRAY['Drago','Bruco'],
  now(), true);
"
docker compose up -d --build backend
curl -s 'http://localhost/api/v1/listings?contrada=Drago' | python3 -m json.tool | grep -A2 contrada_candidates
curl -s 'http://localhost/api/v1/listings?contrada=Bruco' | python3 -m json.tool | grep -A2 contrada_candidates
```

Expected: the test listing appears in both responses' `listings` array, each with
`"contrada_candidates": ["Drago", "Bruco"]`.

- [ ] **Step 4: Commit**

```bash
git add backend/app/api/listings.py
git commit -m "Filter and expose contested contrada candidates on GET /listings"
```

---

### Task 5: `GET /contrade` — counts include contested candidates

**Files:**
- Modify: `backend/app/api/contrade.py:36-45`

**Interfaces:**
- Consumes: `Listing.contrada_candidates` (Task 1).
- Produces: each `{name, terzo, count}` entry's `count` now includes listings where
  `name` is only present in `contrada_candidates`, not just the direct `contrada` match.

- [ ] **Step 1: Add a second count query for contested candidates and merge**

In `backend/app/api/contrade.py`, replace the count-building block (currently lines
36-45):

```python
    stmt = (
        select(Listing.contrada, func.count(Listing.id).label("count"))
        .where(Listing.is_active.is_(True))
        .where(Listing.contrada.isnot(None))
    )
    if tipo in ("vendita", "affitto"):
        stmt = stmt.where(Listing.listing_type == tipo)
    stmt = stmt.group_by(Listing.contrada)
    counts_result = await db.execute(stmt)
    counts = {row.contrada: row.count for row in counts_result}
```

with:

```python
    stmt = (
        select(Listing.contrada, func.count(Listing.id).label("count"))
        .where(Listing.is_active.is_(True))
        .where(Listing.contrada.isnot(None))
    )
    candidate_name = func.unnest(Listing.contrada_candidates).label("candidate_name")
    candidate_stmt = (
        select(candidate_name, func.count(Listing.id).label("count"))
        .where(Listing.is_active.is_(True))
    )
    if tipo in ("vendita", "affitto"):
        stmt = stmt.where(Listing.listing_type == tipo)
        candidate_stmt = candidate_stmt.where(Listing.listing_type == tipo)
    stmt = stmt.group_by(Listing.contrada)
    candidate_stmt = candidate_stmt.group_by(candidate_name)

    counts_result = await db.execute(stmt)
    counts: dict[str, int] = {row.contrada: row.count for row in counts_result}

    candidate_counts_result = await db.execute(candidate_stmt)
    for row in candidate_counts_result:
        counts[row.candidate_name] = counts.get(row.candidate_name, 0) + row.count
```

- [ ] **Step 2: Manually verify against a running stack**

Using the same test listing inserted in Task 4 Step 3 (`contrada_candidates =
ARRAY['Drago','Bruco']`, `contrada` NULL):

```bash
docker compose up -d --build backend
curl -s 'http://localhost/api/v1/contrade' | python3 -m json.tool | grep -B2 -A1 '"count"' | grep -A2 -E 'Drago|Bruco'
```

Expected: both the `Drago` and `Bruco` entries have a `count` that is at least 1
higher than before the test row was inserted (exact baseline depends on existing
data — just confirm both counts include the contested listing).

- [ ] **Step 3: Clean up the manual test row**

```bash
docker compose exec postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "
DELETE FROM listings WHERE external_id = 'test-contested-1';
"
```

- [ ] **Step 4: Commit**

```bash
git add backend/app/api/contrade.py
git commit -m "Count contested contrada candidates in GET /contrade"
```

---

### Task 6: Frontend badge always shows "Incerto"

**Files:**
- Modify: `frontend/components.jsx:80-103` (`ContradaBadge`)

**Interfaces:**
- Consumes: `listing.contrada`, `listing.contrada_confidence` (unchanged props on `ContradaBadge`).
- Produces: no new props — same `<ContradaBadge contrada confidence size/>` call sites
  in `frontend/components.jsx:169` and `frontend/app.jsx:173,494` keep working unchanged.

- [ ] **Step 1: Update `ContradaBadge`**

In `frontend/components.jsx`, replace the current implementation (lines 80-103):

```jsx
function ContradaBadge({ contrada, size = "sm", confidence = "certain" }) {
  const c = window.CONTRADA_BY_NAME[contrada];
  if (!c) {
    if (confidence !== 'uncertain') return null;
    return (
      <span className={`contrada-badge contrada-badge--${size} contrada-badge--unknown`}>
        <span className="contrada-badge__name">Incerto</span>
      </span>
    );
  }
  const cls = `contrada-badge contrada-badge--${size}${confidence === 'uncertain' ? ' contrada-badge--uncertain' : ''}`;
  return (
    <span className={cls} style={{ background: c.color, color: c.text }}>
      <span className="contrada-badge__dot" style={{ background: c.text, opacity: 0.55 }}></span>
      <span className="contrada-badge__name">{c.name}</span>
      {confidence === 'uncertain' && (
        <span className="contrada-badge__warn" title="Zona di confine tra più contrade">
          <Icon.Warning width="11" height="11"/>
        </span>
      )}
    </span>
  );
}
```

with:

```jsx
function ContradaBadge({ contrada, size = "sm", confidence = "certain" }) {
  const c = window.CONTRADA_BY_NAME[contrada];
  if (!c) {
    if (confidence !== 'uncertain') return null;
    return (
      <span className={`contrada-badge contrada-badge--${size} contrada-badge--unknown`}>
        <span className="contrada-badge__name">Incerto</span>
      </span>
    );
  }
  const cls = `contrada-badge contrada-badge--${size}${confidence === 'uncertain' ? ' contrada-badge--uncertain' : ''}`;
  return (
    <span className={cls} style={{ background: c.color, color: c.text }}>
      <span className="contrada-badge__dot" style={{ background: c.text, opacity: 0.55 }}></span>
      <span className="contrada-badge__name">
        {c.name}{confidence === 'uncertain' ? ' · Incerto' : ''}
      </span>
      {confidence === 'uncertain' && (
        <span className="contrada-badge__warn" title="Zona di confine tra più contrade">
          <Icon.Warning width="11" height="11"/>
        </span>
      )}
    </span>
  );
}
```

- [ ] **Step 2: Manually verify in the browser**

There's no JS test runner in this project (`frontend/` is a static Babel-in-browser
prototype with no `package.json` — see `frontend/Contrade Casa.html`), so this is a
visual check instead of an automated test. With the backend running (Task 4/5 stack)
and the test listing still present (re-insert it if you cleaned it up already, using
the same INSERT as Task 4 Step 3, or use `contrada = 'Istrice'`, `contrada_confidence
= 'uncertain'`, `contrada_candidates = '{}'` for the single-known-contrada case):

```bash
open "http://localhost:3300/Contrade%20Casa.html"
```

Expected:
- A listing with `contrada = NULL, contrada_confidence = 'uncertain'` shows a badge
  reading exactly "Incerto" (unchanged from before).
- A listing with `contrada = 'Istrice', contrada_confidence = 'uncertain'` shows a
  badge reading "Istrice · Incerto" with the warning icon (previously showed only
  "Istrice" + icon, no text label).
- A listing with `contrada = 'Istrice', contrada_confidence = 'certain'` is unaffected,
  showing plain "Istrice" with no warning icon or extra text.

- [ ] **Step 3: Commit**

```bash
git add frontend/components.jsx
git commit -m "Always show explicit 'Incerto' label on uncertain-confidence badges"
```

---

### Task 7: Frontend detail page — name the contested contrade in the warning text

**Files:**
- Modify: `frontend/app.jsx:502-514`

**Interfaces:**
- Consumes: `listing.contrada_candidates` (new field from Task 4, already present on
  every listing object returned by `GET /listings/{id}`).

- [ ] **Step 1: Update the warning box**

In `frontend/app.jsx`, replace the current uncertain-confidence warning block
(currently lines 502-514):

```jsx
            {listing.contrada_confidence === 'uncertain' && (
              <div style={{
                display: 'inline-flex', alignItems: 'flex-start', gap: 10,
                padding: '12px 16px', background: 'var(--accent-soft)',
                borderRadius: 'var(--radius)', fontSize: 13, color: 'var(--accent)',
              }}>
                <Icon.Warning width="18" height="18" style={{ marginTop: 1, flexShrink: 0 }}/>
                <div>
                  <b>Zona di confine</b> tra più contrade. L'attribuzione è basata sull'indirizzo
                  ma potrebbe non essere precisa.
                </div>
              </div>
            )}
```

with:

```jsx
            {listing.contrada_confidence === 'uncertain' && (
              <div style={{
                display: 'inline-flex', alignItems: 'flex-start', gap: 10,
                padding: '12px 16px', background: 'var(--accent-soft)',
                borderRadius: 'var(--radius)', fontSize: 13, color: 'var(--accent)',
              }}>
                <Icon.Warning width="18" height="18" style={{ marginTop: 1, flexShrink: 0 }}/>
                <div>
                  {listing.contrada_candidates && listing.contrada_candidates.length >= 2 ? (
                    <>
                      <b>Zona di confine</b> tra {listing.contrada_candidates.join(' e ')}.
                      L'attribuzione è basata sull'indirizzo ma potrebbe non essere precisa.
                    </>
                  ) : (
                    <>
                      <b>Zona di confine</b> tra più contrade. L'attribuzione è basata sull'indirizzo
                      ma potrebbe non essere precisa.
                    </>
                  )}
                </div>
              </div>
            )}
```

(`.join(' e ')` for 2 names reads as "Drago e Bruco"; for 3+ it reads as "Drago e Bruco
e Selva" — plain and correct Italian for this rare edge case, no need for an Oxford-style
serial-comma joiner here.)

- [ ] **Step 2: Manually verify in the browser**

Same manual setup as Task 6 Step 2. Using the two-candidate test listing from Task 4
Step 3 (`contrada_candidates = ARRAY['Drago','Bruco']`):

```bash
open "http://localhost:3300/#/annuncio/<id-of-the-test-listing>"
```

Expected: the warning box reads "Zona di confine tra Drago e Bruco. L'attribuzione è
basata sull'indirizzo ma potrebbe non essere precisa." For a listing with
`contrada_candidates = []` (or absent), it still reads the original generic
"Zona di confine tra più contrade..." text.

- [ ] **Step 3: Commit**

```bash
git add frontend/app.jsx
git commit -m "Name the contested contrade in the uncertain-listing warning text"
```

---

### Task 8: Final end-to-end verification and cleanup

**Files:** none (verification only)

- [ ] **Step 1: Run the full backend test suite**

Run: `cd backend && poetry run pytest tests/ -v`
Expected: all tests from Tasks 2 and 3 PASS.

- [ ] **Step 2: Confirm no leftover manual test data**

```bash
docker compose exec postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "
SELECT external_id FROM listings WHERE external_id LIKE 'test-contested-%';
"
```

Expected: 0 rows. If any remain (e.g. from Task 6/7's re-insert), delete them:

```bash
docker compose exec postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "
DELETE FROM listings WHERE external_id LIKE 'test-contested-%';
"
```

- [ ] **Step 3: Full-stack smoke check**

```bash
docker compose up -d --build
curl -s 'http://localhost/api/v1/health'
curl -s 'http://localhost/api/v1/contrade' | python3 -m json.tool | head -20
```

Expected: `/health` returns 200, `/contrade` returns the 17-contrada list with counts,
no errors in `docker compose logs backend --tail 50`.
