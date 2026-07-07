"""One-off backfills for already-ingested listings.

floors: re-parse the `floor` column from stored raw_data using the current
normalizer logic. Fixes rows scraped before floor-code parsing existed — ground
floor ("T"/"bj"), rialzato, seminterrato etc. were dropped to NULL, so the
"piano terra" (floor == 0) filter matched nothing. Idempotent. Run inside the
backend container:

    docker compose exec -T backend python -m app.scraping.backfill floors
"""

import argparse
import asyncio
import logging

from sqlalchemy import select

from app.db.database import AsyncSessionLocal
from app.db.models import Listing
from app.scraping.normalizer import _parse_floor

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)


def _raw_floor(listing: Listing):
    """The source-specific location of the raw floor value inside raw_data."""
    raw = listing.raw_data or {}
    if listing.source == "immobiliare":
        return (raw.get("_enhanced") or {}).get("floor")
    return raw.get("floor")  # idealista stores it flat


async def backfill_floors() -> dict:
    scanned = 0
    updated = 0
    async with AsyncSessionLocal() as db:
        listings = (await db.execute(select(Listing))).scalars().all()
        for listing in listings:
            scanned += 1
            new_floor = _parse_floor(_raw_floor(listing))
            if new_floor != listing.floor:
                listing.floor = new_floor
                updated += 1
        await db.commit()
    return {"scanned": scanned, "updated": updated}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a one-off data backfill.")
    parser.add_argument("task", choices=["floors"], help="Which backfill to run.")
    args = parser.parse_args()

    if args.task == "floors":
        summary = asyncio.run(backfill_floors())
        logger.info("backfill floors: %s", summary)


if __name__ == "__main__":
    main()
