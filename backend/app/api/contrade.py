from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.db.models import Listing

router = APIRouter(prefix="/contrade", tags=["contrade"])

_CONTRADE_ORDERED = [
    ("Aquila", "Terzo di Città"),
    ("Chiocciola", "Terzo di Città"),
    ("Onda", "Terzo di Città"),
    ("Pantera", "Terzo di Città"),
    ("Selva", "Terzo di Città"),
    ("Tartuca", "Terzo di Città"),
    ("Civetta", "Terzo di San Martino"),
    ("Leocorno", "Terzo di San Martino"),
    ("Nicchio", "Terzo di San Martino"),
    ("Torre", "Terzo di San Martino"),
    ("Valdimontone", "Terzo di San Martino"),
    ("Bruco", "Terzo di Camollia"),
    ("Drago", "Terzo di Camollia"),
    ("Giraffa", "Terzo di Camollia"),
    ("Istrice", "Terzo di Camollia"),
    ("Lupa", "Terzo di Camollia"),
    ("Oca", "Terzo di Camollia"),
]


@router.get("")
async def list_contrade(
    db: AsyncSession = Depends(get_db),
    tipo: str | None = None,
):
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

    return [
        {"name": name, "terzo": terzo, "count": counts.get(name, 0)}
        for name, terzo in _CONTRADE_ORDERED
    ]
