import math
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import extract, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.db.models import Listing

router = APIRouter(prefix="/listings", tags=["listings"])


def _listing_to_dict(row: Listing, include_description: bool = False) -> dict:
    d = {
        "id": str(row.id),
        "source": row.source,
        "source_url": row.source_url,
        "listing_type": row.listing_type,
        "title": row.title,
        "price": row.price,
        "price_per_sqm": row.price_per_sqm,
        "size": row.size,
        "rooms": row.rooms,
        "bathrooms": row.bathrooms,
        "floor": row.floor,
        "floor_total": row.floor_total,
        "address_raw": row.address_raw,
        "street_name": row.street_name,
        "civic_number": row.civic_number,
        "contrada": row.contrada,
        "contrada_confidence": row.contrada_confidence,
        "contrada_candidates": row.contrada_candidates or [],
        "images": row.images or [],
        "features": row.features or [],
        "scraped_at": row.scraped_at.isoformat() if row.scraped_at else None,
        "first_seen_at": row.first_seen_at.isoformat() if row.first_seen_at else None,
    }
    if include_description:
        d["description"] = row.description
    return d


@router.get("")
async def list_listings(
    db: Annotated[AsyncSession, Depends(get_db)],
    contrada: str | None = Query(None, description="Comma-separated list of contrade"),
    tipo: str | None = Query(None, pattern="^(vendita|affitto)$"),
    prezzo_min: int | None = None,
    prezzo_max: int | None = None,
    size_min: int | None = None,
    size_max: int | None = None,
    rooms_min: int | None = None,
    bathrooms_min: int | None = None,
    floor_min: int | None = None,
    floor_max: int | None = None,
    source: str | None = Query(None, pattern="^(immobiliare|idealista)$"),
    sort: str = Query("best", pattern="^(best|newest|price_asc|price_desc|size_asc)$"),
    page: int = Query(1, ge=1),
    per_page: int = Query(24, ge=1, le=48),
):
    stmt = select(Listing).where(Listing.is_active.is_(True))

    if contrada:
        contrade_list = [c.strip() for c in contrada.split(",") if c.strip()]
        stmt = stmt.where(
            Listing.contrada.in_(contrade_list)
            | Listing.contrada_candidates.overlap(contrade_list)
        )
    if tipo:
        stmt = stmt.where(Listing.listing_type == tipo)
    if prezzo_min is not None:
        stmt = stmt.where(Listing.price >= prezzo_min)
    if prezzo_max is not None:
        stmt = stmt.where(Listing.price <= prezzo_max)
    if size_min is not None:
        stmt = stmt.where(Listing.size >= size_min)
    if size_max is not None:
        stmt = stmt.where(Listing.size <= size_max)
    if rooms_min is not None:
        stmt = stmt.where(Listing.rooms >= rooms_min)
    if bathrooms_min is not None:
        stmt = stmt.where(Listing.bathrooms >= bathrooms_min)
    if floor_min is not None:
        stmt = stmt.where(Listing.floor >= floor_min)
    if floor_max is not None:
        stmt = stmt.where(Listing.floor <= floor_max)
    if source:
        stmt = stmt.where(Listing.source == source)

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = (await db.execute(count_stmt)).scalar_one()

    if sort == "price_asc":
        stmt = stmt.order_by(Listing.price.asc().nullslast())
    elif sort == "price_desc":
        stmt = stmt.order_by(Listing.price.desc().nullslast())
    elif sort == "size_asc":
        stmt = stmt.order_by(Listing.size.asc().nullslast())
    elif sort == "newest":
        stmt = stmt.order_by(Listing.scraped_at.desc())
    else:  # "best": static quality + freshness bonus (20 pts, linear decay to 0 over 60 days)
        age_days = extract("epoch", func.now() - Listing.first_seen_at) / 86400.0
        freshness = 20.0 * func.greatest(0.0, 1.0 - age_days / 60.0)
        stmt = stmt.order_by(
            (Listing.quality_score + freshness).desc().nullslast(),
            Listing.scraped_at.desc(),
        )

    stmt = stmt.offset((page - 1) * per_page).limit(per_page)
    rows = (await db.execute(stmt)).scalars().all()

    return {
        "listings": [_listing_to_dict(r) for r in rows],
        "total": total,
        "page": page,
        "per_page": per_page,
        "total_pages": math.ceil(total / per_page) if total else 0,
    }


@router.get("/{listing_id}")
async def get_listing(listing_id: str, db: Annotated[AsyncSession, Depends(get_db)]):
    row = (
        await db.execute(
            select(Listing).where(Listing.id == listing_id, Listing.is_active.is_(True))
        )
    ).scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Listing not found")
    return _listing_to_dict(row, include_description=True)
