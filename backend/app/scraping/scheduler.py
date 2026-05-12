"""
APScheduler setup — runs scraping for all sources on a configurable interval.
"""

import asyncio
import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.core.config import settings
from app.scraping.runner import run_scraping

logger = logging.getLogger(__name__)

_scheduler = AsyncIOScheduler()


async def _scheduled_scraping():
    for source in ("immobiliare", "idealista"):
        try:
            await run_scraping(source)
        except Exception:
            logger.exception("Scheduled scraping failed for %s", source)
        await asyncio.sleep(60)  # brief pause between sources


def start_scheduler():
    _scheduler.add_job(
        _scheduled_scraping,
        trigger="interval",
        hours=settings.scraping_interval_hours,
        id="scraping_all",
        replace_existing=True,
    )
    _scheduler.start()
    logger.info("Scheduler started — interval: %dh", settings.scraping_interval_hours)


def stop_scheduler():
    if _scheduler.running:
        _scheduler.shutdown(wait=False)
