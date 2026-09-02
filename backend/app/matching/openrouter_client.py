"""
Thin async wrapper around the OpenRouter chat completions API, used to
extract {street_name, civic_number, civic_letter} from messy scraped
address strings in a single batched request.
"""

import json
import logging
from typing import TypedDict

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

OPENROUTER_BASE = "https://openrouter.ai/api/v1"
# Free-tier models can be slow (observed ~13 tokens/sec); a batch's whole JSON
# array must be generated before the response returns, so this needs enough
# headroom for the largest configured batch size, not just a single-item call.
_TIMEOUT_SECONDS = 180


def _strip_nul(value):
    """Remove NUL (0x00) from a model-generated string.

    PostgreSQL text/varchar and jsonb both reject 0x00, and the caches insert a
    whole batch in one statement — so a single NUL anywhere in a model response
    aborts the entire scraping run for that source. Models emit one rarely but
    do (seen from deepseek/deepseek-v4-flash on 2026-09-02); the portal payloads
    themselves are clean, so this is the boundary to sanitize.

    Non-string values (None, ints) pass through untouched.
    """
    if not isinstance(value, str):
        return value
    return value.replace("\x00", "")

_SYSTEM_PROMPT = """\
You extract street name and civic (house) number from real-estate listing \
addresses in Siena, Italy. Addresses are messy: some omit the street type \
word, some append an unrelated district/zone label after the street \
(e.g. "Fuori Porta Camollia", "Duprè - Piazza del Mercato"), some use \
abbreviations.

Rules:
- street_name: the official-style street name including its type word \
(e.g. "Via di Pantaneto", "Piazza del Campo", "Piazzetta Luigi Bonelli"), \
taken as literally as possible from the input. Do not invent or correct a \
street name — if the address doesn't clearly state one, output null.
- civic_number: the house number as an integer, or null if absent/unclear.
- civic_letter: a single letter suffix on the civic number (e.g. "12A" -> \
civic_number=12, civic_letter="A"), or null.
- Siena's postal code "53100" is NOT a civic number — if you see it where a \
civic number would be, treat civic_number as null.
- Ignore trailing district/zone labels after the street+civic — they are \
not part of the street name.

Respond with strict JSON only, no prose, in this exact shape:
{"results": [{"i": <input index>, "street_name": <string or null>, \
"civic_number": <integer or null>, "civic_letter": <string or null>}, ...]}

The results array may omit indices you cannot parse — do not fabricate \
values for them. "i" must match the bracketed index of the input line.

Examples:
Input:
[0] Via di Salicotto, 12, Siena SI
[1] Piazza del Campo, Siena
[2] Via Roma 15A
[3] Via Piave, 1, Fuori Porta Camollia, Siena
[4] Banchi di Sopra, 16
[5] Siena, 53100
Output:
{"results": [
  {"i": 0, "street_name": "Via di Salicotto", "civic_number": 12, "civic_letter": null},
  {"i": 1, "street_name": "Piazza del Campo", "civic_number": null, "civic_letter": null},
  {"i": 2, "street_name": "Via Roma", "civic_number": 15, "civic_letter": "A"},
  {"i": 3, "street_name": "Via Piave", "civic_number": 1, "civic_letter": null},
  {"i": 4, "street_name": "Banchi di Sopra", "civic_number": 16, "civic_letter": null},
  {"i": 5, "street_name": null, "civic_number": null, "civic_letter": null}
]}
"""


class ExtractedAddress(TypedDict):
    street_name: str | None
    civic_number: int | None
    civic_letter: str | None


_TRANSLATE_SYSTEM_PROMPT = """\
You translate real-estate listing descriptions to Italian. For each numbered \
input text: if it is already written in Italian, return it completely \
unchanged. If it is written in another language (e.g. English), translate it \
into natural, fluent Italian, preserving every fact, number, and detail — do \
not summarize, shorten, or add anything.

Respond with strict JSON only, no prose, in this exact shape:
{"results": [{"i": <input index>, "text": <translated or unchanged string>}, ...]}

The results array may omit indices you cannot process — do not fabricate \
values for them. "i" must match the bracketed index of the input line.
"""


class OpenRouterError(Exception):
    pass


class OpenRouterClient:
    def __init__(self, token: str = ""):
        self._token = token or settings.openrouter_api_key
        self._headers = {
            "Authorization": f"Bearer {self._token}",
            "Content-Type": "application/json",
        }

    async def _chat(self, model: str, messages: list[dict]) -> str:
        url = f"{OPENROUTER_BASE}/chat/completions"
        payload = {
            "model": model,
            "messages": messages,
            "temperature": 0,
            "response_format": {"type": "json_object"},
        }
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
            resp = await client.post(url, json=payload, headers=self._headers)
            resp.raise_for_status()
            data = resp.json()
        try:
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError) as exc:
            raise OpenRouterError(f"Malformed OpenRouter response: {data}") from exc

    async def extract_addresses_batch(
        self, addresses: list[str]
    ) -> tuple[dict[int, ExtractedAddress], str | None]:
        """
        Extracts street/civic info for a batch of raw address strings.
        Returns ({index: ExtractedAddress}, model_used) — missing indices
        mean the model couldn't parse that entry. Tries the primary free
        model, then the free fallback, then a paid fallback, on any hard
        failure. Never raises — returns ({}, None) if all three fail, so the
        caller can fall back to the existing regex-based extraction for the
        whole batch.
        """
        messages = self._build_messages(addresses)
        models = (
            settings.openrouter_model_primary,
            settings.openrouter_model_fallback,
            settings.openrouter_model_paid_fallback,
        )
        for model in models:
            if not model:
                continue
            try:
                content = await self._chat(model, messages)
                parsed = self._parse_response(content, expected_count=len(addresses))
                logger.info(
                    "OpenRouter batch of %d resolved via %s (%d hits)",
                    len(addresses), model, len(parsed),
                )
                return parsed, model
            except (OpenRouterError, httpx.HTTPError, ValueError) as exc:
                logger.warning("OpenRouter model %s failed for batch: %s", model, exc)
                continue
        logger.error("All OpenRouter models failed for batch of %d addresses", len(addresses))
        return {}, None

    async def translate_batch(
        self, texts: list[str]
    ) -> tuple[dict[int, str], str | None]:
        """
        Translates a batch of description texts to Italian (no-op if already
        Italian). Returns ({index: translated_text}, model_used) — same
        try-primary-then-fallback-then-paid, never-raises contract as
        extract_addresses_batch.
        """
        messages = [
            {"role": "system", "content": _TRANSLATE_SYSTEM_PROMPT},
            {"role": "user", "content": "\n\n".join(f"[{i}] {t}" for i, t in enumerate(texts))},
        ]
        models = (
            settings.openrouter_model_primary,
            settings.openrouter_model_fallback,
            settings.openrouter_model_paid_fallback,
        )
        for model in models:
            if not model:
                continue
            try:
                content = await self._chat(model, messages)
                parsed = self._parse_translate_response(content, expected_count=len(texts))
                logger.info(
                    "OpenRouter translation batch of %d resolved via %s (%d hits)",
                    len(texts), model, len(parsed),
                )
                return parsed, model
            except (OpenRouterError, httpx.HTTPError, ValueError) as exc:
                logger.warning("OpenRouter model %s failed for translation batch: %s", model, exc)
                continue
        logger.error("All OpenRouter models failed for translation batch of %d texts", len(texts))
        return {}, None

    @staticmethod
    def _parse_translate_response(content: str, expected_count: int) -> dict[int, str]:
        try:
            data = json.loads(content)
            results = data["results"]
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            raise OpenRouterError(f"Unparseable OpenRouter content: {content!r}") from exc

        parsed: dict[int, str] = {}
        for entry in results:
            try:
                i = entry["i"]
                text = entry["text"]
            except (KeyError, TypeError):
                continue
            if not isinstance(i, int) or not (0 <= i < expected_count):
                continue
            if not isinstance(text, str):
                continue
            text = _strip_nul(text)
            if not text.strip():
                continue
            parsed[i] = text
        return parsed

    @staticmethod
    def _build_messages(addresses: list[str]) -> list[dict]:
        user_lines = "\n".join(f"[{i}] {addr}" for i, addr in enumerate(addresses))
        return [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": user_lines},
        ]

    @staticmethod
    def _parse_response(content: str, expected_count: int) -> dict[int, ExtractedAddress]:
        try:
            data = json.loads(content)
            results = data["results"]
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            raise OpenRouterError(f"Unparseable OpenRouter content: {content!r}") from exc

        parsed: dict[int, ExtractedAddress] = {}
        for entry in results:
            try:
                i = entry["i"]
            except (KeyError, TypeError):
                continue
            if not isinstance(i, int) or not (0 <= i < expected_count):
                logger.debug("Dropping out-of-range OpenRouter result index: %r", entry)
                continue
            # A street_name/civic_letter that is nothing but NULs sanitizes to
            # "", which the matcher would treat as a real (blank) street — so
            # collapse the empty result back to None.
            parsed[i] = {
                "street_name": _strip_nul(entry.get("street_name")) or None,
                "civic_number": entry.get("civic_number"),
                "civic_letter": _strip_nul(entry.get("civic_letter")) or None,
            }
        return parsed


def get_openrouter_client() -> OpenRouterClient:
    return OpenRouterClient()
