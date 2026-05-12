"""
Admin endpoints — manual scraping trigger and run status.
Protected by a simple Bearer token (SECRET_KEY from config).
"""

import asyncio

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.database import get_db
from app.db.models import ScrapingRun
from app.scraping.runner import run_scraping

router = APIRouter(prefix="/admin", tags=["admin"])
_bearer = HTTPBearer()


def _check_auth(creds: HTTPAuthorizationCredentials = Depends(_bearer)):
    if creds.credentials != settings.secret_key:
        raise HTTPException(status_code=401, detail="Unauthorized")


@router.post("/scraping/trigger")
async def trigger_scraping(
    body: dict,
    _: None = Depends(_check_auth),
):
    source = body.get("source", "all")
    sources = ["immobiliare", "idealista"] if source == "all" else [source]

    if any(s not in ("immobiliare", "idealista") for s in sources):
        raise HTTPException(status_code=400, detail="Invalid source")

    async def _run():
        for s in sources:
            await run_scraping(s)

    asyncio.create_task(_run())
    return {"status": "started", "sources": sources}


@router.get("/scraping/runs")
async def get_scraping_runs(
    db: AsyncSession = Depends(get_db),
    _: None = Depends(_check_auth),
):
    rows = (
        await db.execute(
            select(ScrapingRun).order_by(ScrapingRun.started_at.desc()).limit(50)
        )
    ).scalars().all()

    return [
        {
            "id": str(r.id),
            "source": r.source,
            "status": r.status,
            "started_at": r.started_at.isoformat() if r.started_at else None,
            "completed_at": r.completed_at.isoformat() if r.completed_at else None,
            "listings_found": r.listings_found,
            "listings_new": r.listings_new,
            "listings_updated": r.listings_updated,
            "listings_deactivated": r.listings_deactivated,
            "error_message": r.error_message,
        }
        for r in rows
    ]
