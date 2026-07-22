"""
Admin endpoints — manual scraping trigger and run status.
Protected by a simple Bearer token (SECRET_KEY from config),
enforced by core/security.py::require_admin.
"""

import asyncio
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import require_admin
from app.db.database import get_db
from app.db.models import ScrapingRun
from app.scraping.runner import run_scraping

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])

# asyncio only keeps weak references to tasks: without a hard reference a
# fire-and-forget scraping run can be garbage-collected mid-flight.
_background_tasks: set[asyncio.Task] = set()


class TriggerRequest(BaseModel):
    source: Literal["all", "immobiliare", "idealista"] = "all"


@router.post("/scraping/trigger")
async def trigger_scraping(body: TriggerRequest):
    sources = ["immobiliare", "idealista"] if body.source == "all" else [body.source]

    async def _run():
        for s in sources:
            await run_scraping(s)

    task = asyncio.create_task(_run())
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return {"status": "started", "sources": sources}


@router.get("/scraping/runs")
async def get_scraping_runs(db: AsyncSession = Depends(get_db)):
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
