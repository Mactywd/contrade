"""Tests for normalizer helpers, esp. floor-code parsing.

The portals encode ground/basement floors as non-numeric codes rather than
integers — immobiliare uses Italian abbreviations (T=terra, R=rialzato,
S=seminterrato), idealista uses Spanish ones (bj=bajo, en=entresuelo,
ss/st=sótano). `_safe_int` alone drops all of these to NULL, which is why the
"piano terra" (floor == 0) filter matched nothing. `_parse_floor` maps them to
integers where 0 == ground floor.
"""

import pytest

from app.scraping.normalizer import _idealista_features, _parse_floor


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


class TestIdealistaFeatures:
    """idealista's `features` is a dict of camelCase boolean flags
    ("hasAirConditioning": true); immobiliare's amenities are readable Italian
    labels ("aria condizionata"). `_idealista_features` translates the former
    into the latter so both sources render consistently in the UI."""

    def test_true_flags_become_italian_labels(self):
        raw = {"features": {
            "hasAirConditioning": True,
            "hasTerrace": True,
            "hasGarden": True,
            "hasSwimmingPool": True,
            "hasBoxRoom": True,
        }}
        assert _idealista_features(raw) == [
            "aria condizionata", "terrazzo", "giardino", "piscina", "cantina",
        ]

    def test_false_flags_are_dropped(self):
        raw = {"features": {"hasAirConditioning": False, "hasTerrace": True}}
        assert _idealista_features(raw) == ["terrazzo"]

    def test_double_bathroom(self):
        raw = {"features": {"hasDoubleBathroom": True}}
        assert _idealista_features(raw) == ["doppi servizi"]

    def test_unknown_flag_is_humanized_not_camelcase(self):
        raw = {"features": {"hasCentralHeating": True}}
        assert _idealista_features(raw) == ["central heating"]

    def test_top_level_lift_and_parking(self):
        raw = {
            "features": {},
            "hasLift": True,
            "parkingSpace": {"hasParkingSpace": True, "isParkingSpaceIncludedInPrice": True},
        }
        assert _idealista_features(raw) == ["ascensore", "posto auto"]

    def test_lift_false_or_missing_parking_add_nothing(self):
        assert _idealista_features({"features": {}, "hasLift": False}) == []
        assert _idealista_features({"features": {}, "parkingSpace": None}) == []

    def test_non_dict_features_passthrough(self):
        # seed/legacy data may carry a plain list of labels already
        raw = {"features": ["terrazzo", "arredato"]}
        assert _idealista_features(raw) == ["terrazzo", "arredato"]

    def test_empty(self):
        assert _idealista_features({}) == []
