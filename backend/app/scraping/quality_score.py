"""
Static quality score (0-100) behind the "best" sort.

Components:
  - contrada match confidence (40)
  - listing completeness       (35)
  - price competitiveness vs the median price/sqm of active
    listings of the same listing_type (25)

Recomputed for ALL active listings at the end of every scraping run
(the median depends on the whole dataset, so per-item computation at
upsert time would drift). Freshness is NOT part of this score: it is
added at query time in the listings API.

Standalone backfill:
    python -m app.scraping.quality_score
"""

import asyncio
import logging

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Listing

logger = logging.getLogger(__name__)

_CONFIDENCE_POINTS = {"certain": 40.0, "probable": 28.0, "uncertain": 16.0, "none": 0.0}
_PRICE_NEUTRAL = 12.0


def _completeness_points(
    images_count: int,
    description: str | None,
    size: int | None,
    rooms: int | None,
    bathrooms: int | None,
    floor: int | None,
) -> float:
    points = min(images_count, 8) / 8 * 15.0
    if description and len(description.strip()) >= 200:
        points += 8.0
    for value in (size, rooms, bathrooms, floor):
        if value is not None:
            points += 3.0
    return points


def _price_points(price_per_sqm: int | None, median_price_per_sqm: float | None) -> float:
    # Truthiness on purpose: 0 is junk data, treated as missing; also guards
    # the median==0 division.
    if not price_per_sqm or not median_price_per_sqm:
        return _PRICE_NEUTRAL
    ratio = price_per_sqm / median_price_per_sqm
    if ratio <= 0.8:
        return 25.0
    if ratio >= 1.3:
        return 0.0
    if ratio <= 1.0:
        return 25.0 - (ratio - 0.8) / 0.2 * (25.0 - _PRICE_NEUTRAL)
    return _PRICE_NEUTRAL - (ratio - 1.0) / 0.3 * _PRICE_NEUTRAL


def compute_quality_score(
    *,
    contrada_confidence: str,
    images_count: int,
    description: str | None,
    size: int | None,
    rooms: int | None,
    bathrooms: int | None,
    floor: int | None,
    price_per_sqm: int | None,
    median_price_per_sqm: float | None,
) -> float:
    return (
        _CONFIDENCE_POINTS.get(contrada_confidence, 0.0)
        + _completeness_points(images_count, description, size, rooms, bathrooms, floor)
        + _price_points(price_per_sqm, median_price_per_sqm)
    )


async def recompute_quality_scores(db: AsyncSession) -> int:
    """Recompute quality_score for every active listing. Returns the count."""
    median_rows = await db.execute(
        select(
            Listing.listing_type,
            func.percentile_cont(0.5).within_group(Listing.price_per_sqm.asc()),
        )
        .where(Listing.is_active.is_(True), Listing.price_per_sqm.isnot(None))
        .group_by(Listing.listing_type)
    )
    medians: dict[str, float] = {ltype: float(m) for ltype, m in median_rows.all()}

    listings = (
        (await db.execute(select(Listing).where(Listing.is_active.is_(True)))).scalars().all()
    )
    for listing in listings:
        listing.quality_score = compute_quality_score(
            contrada_confidence=listing.contrada_confidence,
            images_count=len(listing.images or []),
            description=listing.description,
            size=listing.size,
            rooms=listing.rooms,
            bathrooms=listing.bathrooms,
            floor=listing.floor,
            price_per_sqm=listing.price_per_sqm,
            median_price_per_sqm=medians.get(listing.listing_type),
        )
    await db.commit()
    return len(listings)


if __name__ == "__main__":
    from app.db.database import AsyncSessionLocal

    async def _main() -> None:
        logging.basicConfig(level=logging.INFO)
        async with AsyncSessionLocal() as db:
            count = await recompute_quality_scores(db)
        logger.info("Recomputed quality_score for %d active listings", count)

    asyncio.run(_main())
