"""Tests that model-generated strings are stripped of NUL bytes.

PostgreSQL text/varchar cannot store 0x00 ("invalid byte sequence for encoding
UTF8: 0x00"), and neither can jsonb. A model occasionally emits one inside an
otherwise valid JSON response (observed 2026-09-02 from
deepseek/deepseek-v4-flash during a description-translation batch). Because the
whole batch is inserted in one statement and the scrape has no per-batch
recovery, a single NUL aborted the entire idealista run.

The portal payloads themselves were verified clean, so the parsers are the
boundary where this untrusted text enters our domain model — that is where it
gets sanitized.
"""

import json

from app.matching.openrouter_client import OpenRouterClient

NUL = "\x00"


def _payload(entries):
    """Serialize like OpenRouter does: a NUL survives as a \\u0000 escape and
    comes back as a real 0x00 after json.loads."""
    return json.dumps({"results": entries})


class TestTranslateResponseSanitization:
    def test_strips_nul_from_translated_text(self):
        content = _payload([{"i": 0, "text": f"Appartamento{NUL} in centro"}])
        parsed = OpenRouterClient._parse_translate_response(content, expected_count=1)
        assert NUL not in parsed[0]
        assert parsed[0] == "Appartamento in centro"

    def test_strips_multiple_nuls(self):
        content = _payload([{"i": 0, "text": f"{NUL}Bilocale {NUL}luminoso{NUL}"}])
        parsed = OpenRouterClient._parse_translate_response(content, expected_count=1)
        assert NUL not in parsed[0]
        assert parsed[0] == "Bilocale luminoso"

    def test_drops_entry_that_is_only_nul(self):
        """Text of nothing but NULs is empty once sanitized — it must be
        dropped, not cached as an empty translation that would overwrite the
        listing description with a blank string."""
        content = _payload([{"i": 0, "text": NUL * 3}])
        parsed = OpenRouterClient._parse_translate_response(content, expected_count=1)
        assert 0 not in parsed

    def test_clean_text_is_unchanged(self):
        content = _payload([{"i": 0, "text": "Attico con vista"}])
        parsed = OpenRouterClient._parse_translate_response(content, expected_count=1)
        assert parsed[0] == "Attico con vista"


class TestAddressResponseSanitization:
    def test_strips_nul_from_street_name(self):
        content = _payload([
            {"i": 0, "street_name": f"Via di{NUL} Salicotto",
             "civic_number": 12, "civic_letter": None}
        ])
        parsed = OpenRouterClient._parse_response(content, expected_count=1)
        assert NUL not in parsed[0]["street_name"]
        assert parsed[0]["street_name"] == "Via di Salicotto"

    def test_strips_nul_from_civic_letter(self):
        content = _payload([
            {"i": 0, "street_name": "Via Roma",
             "civic_number": 15, "civic_letter": f"A{NUL}"}
        ])
        parsed = OpenRouterClient._parse_response(content, expected_count=1)
        assert parsed[0]["civic_letter"] == "A"

    def test_preserves_none_and_int_fields(self):
        content = _payload([
            {"i": 0, "street_name": None, "civic_number": None, "civic_letter": None}
        ])
        parsed = OpenRouterClient._parse_response(content, expected_count=1)
        assert parsed[0]["street_name"] is None
        assert parsed[0]["civic_number"] is None
        assert parsed[0]["civic_letter"] is None

    def test_street_name_of_only_nul_becomes_none(self):
        """Sanitizing to an empty string would make the matcher treat it as a
        real (blank) street; it must collapse to None instead."""
        content = _payload([
            {"i": 0, "street_name": NUL, "civic_number": 3, "civic_letter": None}
        ])
        parsed = OpenRouterClient._parse_response(content, expected_count=1)
        assert parsed[0]["street_name"] is None
