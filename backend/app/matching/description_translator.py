"""
Translates listing description texts to Italian via a Postgres-backed cache
keyed on the original text, calling OpenRouter (batched, rate-limited) only
for cache misses. Mirrors address_resolver.py's caching/batching approach.
"""

import asyncio
import hashlib
import logging
import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models import DescriptionTranslationCache
from app.matching.openrouter_client import get_openrouter_client

logger = logging.getLogger(__name__)


def _hash_text(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


async def translate_descriptions(db: AsyncSession, texts: list[str]) -> dict[str, str | None]:
    """
    Input: raw description strings (may contain duplicates/blanks).
    Output: {original_text: translated_text | None}.
      - None means no cached result and the LLM couldn't resolve it either
        (or OPENROUTER_API_KEY is unset) — caller should keep the original text.
    """
    distinct = {t.strip() for t in texts if t and t.strip()}
    result: dict[str, str | None] = {t: None for t in distinct}
    if not distinct:
        return result

    hash_to_text = {_hash_text(t): t for t in distinct}
    hashes = list(hash_to_text.keys())

    cached_rows = (
        await db.execute(
            select(DescriptionTranslationCache).where(
                DescriptionTranslationCache.text_hash.in_(hashes)
            )
        )
    ).scalars().all()

    hit_hashes = set()
    for row in cached_rows:
        text = hash_to_text.get(row.text_hash)
        if text is None:
            continue
        hit_hashes.add(row.text_hash)
        result[text] = row.translated_text

    miss_texts = [hash_to_text[h] for h in hashes if h not in hit_hashes]
    if not miss_texts:
        return result

    if not settings.openrouter_api_key:
        logger.info("OPENROUTER_API_KEY not set, skipping translation for %d descriptions", len(miss_texts))
        return result

    client = get_openrouter_client()
    batch_size = settings.openrouter_translation_batch_size
    min_interval = 60.0 / settings.openrouter_requests_per_minute
    batches = [
        miss_texts[start:start + batch_size]
        for start in range(0, len(miss_texts), batch_size)
    ]
    total_batches = len(batches)
    max_concurrency = settings.openrouter_max_concurrency

    async def run_batch(batch_num: int, batch: list[str]):
        translated, model_used = await client.translate_batch(batch)
        return batch_num, batch, translated, model_used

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
    while pending:
        done, pending = await asyncio.wait(
            pending, timeout=min_interval, return_when=asyncio.FIRST_COMPLETED
        )
        for task in done:
            batch_num, batch, translated, model_used = task.result()
            new_rows: list[dict] = []
            for i, text in enumerate(batch):
                translated_text = translated.get(i)
                if translated_text is None:
                    continue  # transient/unresolved — do not cache, retry next run
                result[text] = translated_text
                new_rows.append({
                    "id": uuid.uuid4(),
                    "text_hash": _hash_text(text),
                    "original_text": text,
                    "translated_text": translated_text,
                    "source_model": model_used,
                })

            if new_rows:
                stmt = insert(DescriptionTranslationCache).values(new_rows)
                stmt = stmt.on_conflict_do_nothing(index_elements=["text_hash"])
                await db.execute(stmt)
                await db.commit()
            logger.info(
                "translate_descriptions: batch %d/%d done (%d resolved)",
                batch_num, total_batches, len(new_rows),
            )

        _dispatch_next()

    return result
