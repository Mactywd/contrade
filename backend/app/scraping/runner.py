"""
Orchestrates a full scraping run for one source:
  1. Fetch raw items (placeholder data for now)
  2. Normalize raw items
  3. Upsert into DB
  4. Deactivate stale listings
"""

import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert

from app.db.database import AsyncSessionLocal
from app.db.models import Listing, ScrapingRun
from app.scraping.normalizer import NORMALIZERS
from app.scraping.placeholder import get_placeholder_items

logger = logging.getLogger(__name__)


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
        raw_items = get_placeholder_items(source)
        listings_found = len(raw_items)
        new_count = 0
        updated_count = 0

        async with AsyncSessionLocal() as db:
            for raw in raw_items:
                normalized = normalize(raw)
                if not normalized:
                    continue

                stmt = (
                    insert(Listing)
                    .values(id=uuid.uuid4(), **normalized)
                    .on_conflict_do_update(
                        constraint="uq_listing_external_source",
                        set_={
                            "price": normalized["price"],
                            "price_per_sqm": normalized["price_per_sqm"],
                            "is_active": True,
                            "scraped_at": normalized["scraped_at"],
                            "updated_at": normalized["scraped_at"],
                            "images": normalized["images"],
                            "raw_data": normalized["raw_data"],
                        },
                        where=(Listing.external_id == normalized["external_id"]),
                    )
                    .returning(Listing.first_seen_at)
                )
                result = await db.execute(stmt)
                row = result.fetchone()
                if row and row[0] is None:
                    new_count += 1
                else:
                    updated_count += 1

            await db.commit()

        # Deactivate listings not seen in the last 48h from this source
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
