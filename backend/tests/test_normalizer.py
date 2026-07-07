"""Tests for normalizer helpers, esp. floor-code parsing.

The portals encode ground/basement floors as non-numeric codes rather than
integers — immobiliare uses Italian abbreviations (T=terra, R=rialzato,
S=seminterrato), idealista uses Spanish ones (bj=bajo, en=entresuelo,
ss/st=sótano). `_safe_int` alone drops all of these to NULL, which is why the
"piano terra" (floor == 0) filter matched nothing. `_parse_floor` maps them to
integers where 0 == ground floor.
"""

import pytest

from app.scraping.normalizer import _parse_floor


@pytest.mark.parametrize(
    "value,expected",
    [
        # plain integers
        ("1", 1),
        ("5", 5),
        (3, 3),
        ("-2", -2),  # idealista basement level
        # immobiliare Italian codes (real values seen in prod data)
        ("T", 0),    # terra / ground
        ("t", 0),
        ("R", 0),    # rialzato — raised ground level
        ("S", -1),   # seminterrato / basement
        # idealista Spanish codes
        ("bj", 0),   # bajo / ground
        ("en", 0),   # entresuelo / mezzanine
        ("ss", -1),  # semisótano
        ("st", -1),  # sótano
        # multi-floor / combined strings → first recognizable token
        ("1 - 2", 1),
        ("3 - 4", 3),
        ("S, T", -1),
        ("T, 1", 0),
        ("S - T", -1),
        ("S3", -1),
        # empty / missing → None (unknown, stays NULL)
        ("", None),
        ("   ", None),
        (None, None),
    ],
)
def test_parse_floor(value, expected):
    assert _parse_floor(value) == expected
