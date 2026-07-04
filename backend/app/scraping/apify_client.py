"""
Thin async wrapper around the Apify REST API.
Triggers actor runs, polls for completion, and downloads dataset items.
"""

import asyncio
import logging
from typing import Any

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

APIFY_BASE = "https://api.apify.com/v2"

ACTOR_IMMOBILIARE = "p9QZzUdBCGXMDuKad"  # memo23/immobiliare-scraper
ACTOR_IDEALISTA = "oJTRDX4iyfR3erNnv"  # dz_omar/idealista-scraper-api

_POLL_INTERVAL = 15  # seconds between status checks
_TIMEOUT_SECONDS = 3600  # 1h max per run


class ApifyError(Exception):
    pass


class ApifyClient:
    def __init__(self, token: str = ""):
        self._token = token or settings.apify_api_token
        self._headers = {"Authorization": f"Bearer {self._token}"}

    async def run_actor(self, actor_id: str, input_data: dict) -> str:
        """Triggers an actor run and returns the run ID."""
        url = f"{APIFY_BASE}/acts/{actor_id}/runs"
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(url, json=input_data, headers=self._headers)
            resp.raise_for_status()
            run_id = resp.json()["data"]["id"]
            logger.info("Started Apify run %s for actor %s", run_id, actor_id)
            return run_id

    async def wait_for_run(self, actor_id: str, run_id: str) -> str:
        """Polls until the run is SUCCEEDED or FAILED. Returns dataset_id."""
        url = f"{APIFY_BASE}/acts/{actor_id}/runs/{run_id}"
        elapsed = 0
        async with httpx.AsyncClient(timeout=30) as client:
            while elapsed < _TIMEOUT_SECONDS:
                await asyncio.sleep(_POLL_INTERVAL)
                elapsed += _POLL_INTERVAL
                resp = await client.get(url, headers=self._headers)
                resp.raise_for_status()
                data = resp.json()["data"]
                status = data["status"]
                logger.debug("Run %s status: %s (%ds elapsed)", run_id, status, elapsed)
                if status == "SUCCEEDED":
                    return data["defaultDatasetId"]
                if status in ("FAILED", "ABORTED", "TIMED-OUT"):
                    raise ApifyError(f"Run {run_id} ended with status {status}")
        raise ApifyError(f"Run {run_id} timed out after {_TIMEOUT_SECONDS}s")

    async def get_dataset_items(self, dataset_id: str) -> list[dict]:
        """Downloads all items from an Apify dataset."""
        url = f"{APIFY_BASE}/datasets/{dataset_id}/items"
        all_items: list[dict] = []
        offset = 0
        limit = 1000

        async with httpx.AsyncClient(timeout=60) as client:
            while True:
                resp = await client.get(
                    url,
                    params={"offset": offset, "limit": limit, "clean": "true"},
                    headers=self._headers,
                )
                resp.raise_for_status()
                items = resp.json()
                if not items:
                    break
                all_items.extend(items)
                if len(items) < limit:
                    break
                offset += limit

        logger.info("Downloaded %d items from dataset %s", len(all_items), dataset_id)
        return all_items

    async def scrape(self, actor_id: str, input_data: dict) -> list[dict]:
        """Full cycle: run actor → wait → return items."""
        run_id = await self.run_actor(actor_id, input_data)
        dataset_id = await self.wait_for_run(actor_id, run_id)
        return await self.get_dataset_items(dataset_id)


def get_apify_client() -> ApifyClient:
    return ApifyClient()
