"""
Recomputes contrada / contrada_confidence / contrada_candidates for existing
listings, using only data already stored on each row (address_raw,
street_name, civic_number, address_resolved_via) — no Apify or LLM calls.

Needed because listings scraped before the contrada_candidates column
existed (or before the matcher populated it) have contrada_candidates = {}
even where the current matcher would resolve 2+ contested contrade. Adding
the column via migration doesn't retroactively recompute existing rows.

Usage:
    python -m app.scraping.recompute_contrada

Intended to be run inside the backend container, either by hand or once
after deploying a matcher/runner change that affects existing rows:
    docker compose exec -T backend python -m app.scraping.recompute_contrada
"""

import asyncio
import logging

from sqlalchemy import select

from app.db.database import AsyncSessionLocal
from app.db.models import Listing
from app.matching.contrada_matcher import MatchResult, get_matcher
from app.scraping.runner import _try_zone_match

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


def _recompute_one(listing: Listing, matcher) -> MatchResult:
    if listing.address_resolved_via == "llm":
        if listing.street_name or listing.civic_number is not None:
            return matcher.match_extracted(listing.street_name, listing.civic_number)
        zone_match = _try_zone_match(listing.address_raw or "", matcher)
        return zone_match if zone_match else MatchResult(contrada=None, confidence="none")
    return matcher.match(listing.address_raw) if listing.address_raw else MatchResult(contrada=None, confidence="none")


async def recompute_all() -> int:
    matcher = get_matcher()
    updated = 0

    async with AsyncSessionLocal() as db:
        result = await db.execute(select(Listing))
        listings = result.scalars().all()

        for listing in listings:
            match = _recompute_one(listing, matcher)
            candidates = match.candidates
            if (
                listing.contrada != match.contrada
                or listing.contrada_confidence != match.confidence
                or listing.contrada_candidates != candidates
            ):
                listing.contrada = match.contrada
                listing.contrada_confidence = match.confidence
                listing.contrada_candidates = candidates
                updated += 1

        await db.commit()

    return updated


def main() -> None:
    updated = asyncio.run(recompute_all())
    logger.info("Recomputed contrada matching: %d listing(s) updated", updated)


if __name__ == "__main__":
    main()
