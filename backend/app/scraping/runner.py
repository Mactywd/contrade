"""
Orchestrates a full scraping run for one source:
  1. Fetch raw items via Apify
  2. Normalize raw items
  3. Upsert into DB
  4. Deactivate stale listings
"""

import logging
import re
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, literal_column, select, update
from sqlalchemy.dialects.postgresql import insert

from app.core.config import settings
from app.db.database import AsyncSessionLocal
from app.db.models import Listing, ScrapingRun
from app.scraping.image_cache import cache_images, purge_unreferenced
from app.matching.address_resolver import resolve_addresses
from app.matching.contrada_matcher import MatchResult, get_matcher
from app.matching.description_translator import translate_descriptions
from app.scraping.apify_client import ACTOR_IDEALISTA, ACTOR_IMMOBILIARE, get_apify_client
from app.scraping.normalizer import NORMALIZERS
from app.scraping.quality_score import recompute_quality_scores

logger = logging.getLogger(__name__)

_ACTOR_MAP = {"immobiliare": ACTOR_IMMOBILIARE, "idealista": ACTOR_IDEALISTA}

def _try_zone_match(address_raw: str, matcher) -> MatchResult | None:
    """
    When the LLM confidently finds no real street (address hidden by the
    portal, only a district/zone label remains, e.g. "Duprè - Piazza del
    Mercato, Siena"), try matching each hyphen-separated zone-label segment
    against the CSV directly — idealista's zone labels are sometimes
    themselves real CSV place names (e.g. "Piazza del Mercato").

    A zone label is a landmark hint, not a confirmed street+civic address,
    so a match here is capped at "uncertain" even when a single segment
    would otherwise resolve "certain" on its own — and if segments disagree
    (or a segment is itself split across contrade, e.g. Piazza del Mercato
    between Onda/Torre), no specific contrada is assigned at all.
    """
    text = re.sub(r",?\s*siena\s*$", "", address_raw.strip(), flags=re.IGNORECASE).strip()
    text = text.rstrip(",").strip()

    found_contrade: set[str] = set()
    unresolved_ambiguous = False
    terzo = None
    for segment in text.split(" - "):
        segment = segment.strip()
        if not segment:
            continue
        match = matcher.match_extracted(segment, None)
        if match.confidence == "none":
            continue
        if match.contrada:
            found_contrade.add(match.contrada)
        elif match.candidates:
            # The segment itself is ambiguous between known contrade (e.g. a
            # zone label matching multiple CSV rows) — keep those names
            # instead of discarding them.
            found_contrade.update(match.candidates)
        else:
            # Ambiguous with no derivable name (e.g. a border/"Confine" CSV
            # entry) — still forces the overall result to "no single
            # contrada", distinct from simply having found nothing at all.
            unresolved_ambiguous = True
        terzo = terzo or match.terzo

    if not found_contrade and not unresolved_ambiguous:
        return None
    if len(found_contrade) == 1 and not unresolved_ambiguous:
        return MatchResult(contrada=next(iter(found_contrade)), confidence="uncertain", terzo=terzo)
    return MatchResult(contrada=None, confidence="uncertain", terzo=terzo, candidates=sorted(found_contrade))


def _build_title(property_type: str | None, rooms: int | None, size: int | None, location: str | None) -> str | None:
    parts = [property_type or "Immobile"]
    if rooms:
        parts.append(f"{rooms} local{'e' if rooms == 1 else 'i'}")
    if size:
        parts.append(f"{size} m²")
    title = ", ".join(parts)
    if location:
        title = f"{title} — {location}"
    return title


_ACTOR_INPUT = {
    "immobiliare": {
        "startUrls": [
            "https://www.immobiliare.it/vendita-case/siena/centro-storico/",
            "https://www.immobiliare.it/affitto-case/siena/centro-storico/",
        ],
        "maxItems": 500,
        "includeAgencyDetails": False,
    },
    "idealista": {
        "Property_urls": [
            {"url": "https://www.idealista.it/vendita-case/siena/centro-storico/"},
            {"url": "https://www.idealista.it/affitto-case/siena/centro-storico/"},
        ],
        "desiredResults": 400,
        # Detail payload (different schema, handled by _normalize_idealista_detail):
        # full-res images (1500px vs the 480x360 search covers), real street in
        # ubication.title, native-Italian description. ~2.5x actor cost per item.
        "detailMode": True,
    },
}



def _should_skip_deactivation(listings_found: int, active_count: int) -> bool:
    """True when the run found fewer than half the currently-active listings
    for the source: almost certainly a partial scrape, and deactivating on it
    would wrongly wipe most of the catalog."""
    return listings_found * 2 < active_count


async def run_scraping(source: str) -> dict:
    """
    Runs a full scraping cycle for the given source.
    Returns a summary dict.
    """
    normalize = NORMALIZERS[source]

    async with AsyncSessionLocal() as db:
        run = ScrapingRun(id=uuid.uuid4(), source=source, status="running")
        db.add(run)
        await db.commit()
        run_id_db = run.id

    try:
        client = get_apify_client()
        raw_items = await client.scrape(_ACTOR_MAP[source], _ACTOR_INPUT[source])
        listings_found = len(raw_items)
        new_count = 0
        updated_count = 0

        normalized_items = [n for raw in raw_items if (n := normalize(raw)) is not None]

        async with AsyncSessionLocal() as db:
            address_map = await resolve_addresses(
                db, [n["address_raw"] for n in normalized_items if n.get("address_raw")]
            )
            await db.commit()

        async with AsyncSessionLocal() as db:
            translation_map = await translate_descriptions(
                db, [n["description"] for n in normalized_items if n.get("description")]
            )
            await db.commit()

        for n in normalized_items:
            description = n.get("description")
            if description:
                translated = translation_map.get(description.strip())
                if translated is not None:
                    n["description"] = translated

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

            location = n["street_name"] or n["contrada"]
            n["title"] = _build_title(n.get("title"), n.get("rooms"), n.get("size"), location)

        # Cache images locally: portal URLs (esp. idealista's signed CDN links)
        # expire, so download them while still valid and store /media paths.
        for n in normalized_items:
            n["images"] = await cache_images(n["source"], n["images"])

        async with AsyncSessionLocal() as db:
            for normalized in normalized_items:
                stmt = (
                    insert(Listing)
                    .values(id=uuid.uuid4(), **normalized)
                    .on_conflict_do_update(
                        constraint="uq_listing_external_source",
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
                        where=(Listing.external_id == normalized["external_id"]),
                    )
                    # xmax = 0 on the returned row means it was just inserted, not
                    # updated (first_seen_at can't be used: its server_default
                    # fires on insert too, so it's never NULL to distinguish on).
                    .returning(literal_column("(xmax = 0)").label("inserted"))
                )
                result = await db.execute(stmt)
                row = result.fetchone()
                if row and row[0]:
                    new_count += 1
                else:
                    updated_count += 1

            await db.commit()

        # Deactivate listings not seen in the last 48h from this source —
        # unless this run smells like a partial scrape (actor flakiness or
        # portal rate-limiting can return a fraction of the catalog; seen
        # live 2026-07-22: 64 items vs ~350 active, which deactivated 284
        # perfectly valid listings).
        deactivated_count = 0
        async with AsyncSessionLocal() as db:
            active_count = (
                await db.execute(
                    select(func.count())
                    .select_from(Listing)
                    .where(Listing.source == source, Listing.is_active.is_(True))
                )
            ).scalar_one()
        if _should_skip_deactivation(listings_found, active_count):
            logger.warning(
                "skipping deactivation for %s: run found %d items vs %d active — partial scrape?",
                source, listings_found, active_count,
            )
        else:
            cutoff = datetime.now(tz=timezone.utc) - timedelta(hours=48)
            async with AsyncSessionLocal() as db:
                deactivate_stmt = (
                    update(Listing)
                    .where(Listing.source == source)
                    .where(Listing.scraped_at < cutoff)
                    .where(Listing.is_active.is_(True))
                    .values(is_active=False)
                    .returning(Listing.id)
                )
                result = await db.execute(deactivate_stmt)
                deactivated_count = len(result.fetchall())
                await db.commit()

        # Recompute the static quality score for ALL active listings (both
        # sources): the price/sqm median moved with this ingestion. Must
        # never fail the run.
        try:
            async with AsyncSessionLocal() as db:
                rescored = await recompute_quality_scores(db)
            logger.info("quality score: recomputed for %d active listings", rescored)
        except Exception:
            logger.exception("quality score recompute failed; continuing run")

        # Drop media files no longer referenced by any listing.
        async with AsyncSessionLocal() as db:
            rows = await db.execute(select(Listing.images))
            referenced: set[str] = set()
            for (images,) in rows.all():
                for path in images or []:
                    if isinstance(path, str) and path.startswith(f"{settings.media_url_prefix}/"):
                        referenced.add(path)
            purged = purge_unreferenced(referenced)
        logger.info("media purge: removed=%d referenced=%d", purged, len(referenced))

        async with AsyncSessionLocal() as db:
            run_obj = await db.get(ScrapingRun, run_id_db)
            run_obj.status = "completed"
            run_obj.completed_at = datetime.now(tz=timezone.utc)
            run_obj.listings_found = listings_found
            run_obj.listings_new = new_count
            run_obj.listings_updated = updated_count
            run_obj.listings_deactivated = deactivated_count
            await db.commit()

        logger.info(
            "Scraping %s complete: found=%d new=%d updated=%d deactivated=%d",
            source, listings_found, new_count, updated_count, deactivated_count,
        )
        return {
            "source": source,
            "listings_found": listings_found,
            "listings_new": new_count,
            "listings_updated": updated_count,
            "listings_deactivated": deactivated_count,
        }

    except Exception as exc:
        logger.exception("Scraping %s failed: %s", source, exc)
        async with AsyncSessionLocal() as db:
            run_obj = await db.get(ScrapingRun, run_id_db)
            if run_obj:
                run_obj.status = "failed"
                run_obj.completed_at = datetime.now(tz=timezone.utc)
                run_obj.error_message = str(exc)
                await db.commit()
        raise
