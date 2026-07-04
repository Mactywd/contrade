"""
Resolves raw address strings into {street_name, civic_number, civic_letter}
via a Postgres-backed cache keyed on the raw address text, calling
OpenRouter (batched, rate-limited) only for cache misses.
"""

import asyncio
import hashlib
import logging
import time
import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models import AddressNormalizationCache
from app.matching.openrouter_client import ExtractedAddress, get_openrouter_client

logger = logging.getLogger(__name__)


def _hash_address(address: str) -> str:
    return hashlib.sha256(address.strip().lower().encode("utf-8")).hexdigest()


async def resolve_addresses(
    db: AsyncSession, addresses: list[str]
) -> dict[str, ExtractedAddress | None]:
    """
    Input: raw address strings (may contain duplicates/blanks).
    Output: {address_raw: ExtractedAddress | None}.
      - None means no cached result and the LLM couldn't resolve it either
        (or OPENROUTER_API_KEY is unset) — caller should keep whatever the
        existing regex-based extraction already produced.
      - A dict with all-None fields is a legitimate cached "LLM looked and
        found nothing" result.
    """
    distinct = {a.strip() for a in addresses if a and a.strip()}
    result: dict[str, ExtractedAddress | None] = {a: None for a in distinct}
    if not distinct:
        return result

    hash_to_address = {_hash_address(a): a for a in distinct}
    hashes = list(hash_to_address.keys())

    cached_rows = (
        await db.execute(
            select(AddressNormalizationCache).where(
                AddressNormalizationCache.address_raw_hash.in_(hashes)
            )
        )
    ).scalars().all()

    hit_hashes = set()
    for row in cached_rows:
        addr = hash_to_address.get(row.address_raw_hash)
        if addr is None:
            continue
        hit_hashes.add(row.address_raw_hash)
        result[addr] = {
            "street_name": row.street_name,
            "civic_number": row.civic_number,
            "civic_letter": row.civic_letter,
        }

    miss_addresses = [hash_to_address[h] for h in hashes if h not in hit_hashes]
    if not miss_addresses:
        return result

    if not settings.openrouter_api_key:
        logger.info("OPENROUTER_API_KEY not set, skipping LLM resolution for %d addresses", len(miss_addresses))
        return result

    client = get_openrouter_client()
    batch_size = settings.openrouter_batch_size
    min_interval = 60.0 / settings.openrouter_requests_per_minute
    batches = [
        miss_addresses[start:start + batch_size]
        for start in range(0, len(miss_addresses), batch_size)
    ]
    total_batches = len(batches)

    # Free-tier model latency (60-115s+ per batch) vastly exceeds the
    # inter-request spacing the rate limit allows (3s @ 20/min), so calls are
    # launched concurrently — one new request started every min_interval
    # seconds — instead of waiting for each response before starting the
    # next. Many requests end up in flight at once; only the *launch* rate is
    # throttled, matching how "requests per minute" limits are enforced.
    # Capped well under NVIDIA's observed 32-concurrent-worker limit for the
    # primary free model, otherwise excess requests 502 and cascade into the
    # fallback model, exhausting its rate limit too.
    max_concurrency = settings.openrouter_max_concurrency

    async def run_batch(batch_num: int, batch: list[str]):
        resolved, model_used = await client.extract_addresses_batch(batch)
        return batch_num, batch, resolved, model_used

    batch_iter = iter(enumerate(batches, start=1))
    pending: set[asyncio.Task] = set()

    def _dispatch_next() -> bool:
        if len(pending) >= max_concurrency:
            return False
        try:
            batch_num, batch = next(batch_iter)
        except StopIteration:
            return False
        pending.add(asyncio.create_task(run_batch(batch_num, batch)))
        return True

    _dispatch_next()
    done_count = 0
    while pending:
        done, pending = await asyncio.wait(
            pending, timeout=min_interval, return_when=asyncio.FIRST_COMPLETED
        )
        for task in done:
            batch_num, batch, resolved, model_used = task.result()
            new_rows: list[dict] = []
            for i, addr in enumerate(batch):
                extracted = resolved.get(i)
                if extracted is None:
                    continue  # transient/unresolved — do not cache, retry next run
                result[addr] = extracted
                new_rows.append({
                    "id": uuid.uuid4(),
                    "address_raw": addr,
                    "address_raw_hash": _hash_address(addr),
                    "street_name": extracted["street_name"],
                    "civic_number": extracted["civic_number"],
                    "civic_letter": extracted["civic_letter"],
                    "source_model": model_used,
                    "resolved": True,
                })

            # Commit per batch, not at the end, so an interrupted run (a slow
            # free-tier model, a crash) doesn't lose already-resolved
            # addresses — they'll be cache hits on the next call instead of
            # being redone.
            if new_rows:
                stmt = insert(AddressNormalizationCache).values(new_rows)
                stmt = stmt.on_conflict_do_nothing(index_elements=["address_raw_hash"])
                await db.execute(stmt)
                await db.commit()
            done_count += 1
            logger.info(
                "resolve_addresses: batch %d/%d done (%d resolved)",
                batch_num, total_batches, len(new_rows),
            )

        # Launch at most one new batch per wait-cycle, keeping the launch
        # rate at ~1 per min_interval regardless of how many finished at once.
        _dispatch_next()

    return result
