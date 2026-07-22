"""Tests for normalizer helpers, esp. floor-code parsing.

The portals encode ground/basement floors as non-numeric codes rather than
integers — immobiliare uses Italian abbreviations (T=terra, R=rialzato,
S=seminterrato), idealista uses Spanish ones (bj=bajo, en=entresuelo,
ss/st=sótano). `_safe_int` alone drops all of these to NULL, which is why the
"piano terra" (floor == 0) filter matched nothing. `_parse_floor` maps them to
integers where 0 == ground floor.
"""

import pytest

from app.scraping.normalizer import _idealista_features, _parse_floor, normalize_idealista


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

    def test_list_passthrough_translates_stray_camelcase(self):
        raw = {"features": ["hasAirConditioning", "terrazzo"]}
        assert _idealista_features(raw) == ["aria condizionata", "terrazzo"]

    def test_empty(self):
        assert _idealista_features({}) == []


def _detail_item(**overrides):
    """Minimal realistic detailMode payload (shape from
    data/scrapes/idealista-2026-07-22-detailmode-sample.json)."""
    base = {
        "propertyId": 29064728,
        "adid": 29064728,
        "operation": "sale",
        "price": 800000,
        "priceInfo": {"amount": 800000, "currencySuffix": "€"},
        "propertyType": "homes",
        "detailedType": {"typology": "flat"},
        "extendedPropertyType": "flat",
        "propertyComment": "L'elegante appartamento in pieno centro storico.",
        "ubication": {
            "title": "Via di Calzoleria, 24",
            "latitude": 43.3182349,
            "longitude": 11.3292844,
            "hasHiddenAddress": False,
        },
        "moreCharacteristics": {
            "roomNumber": 8,
            "bathNumber": 2,
            "constructedArea": 280,
            "usableArea": 270,
            "floor": "1",
            "lift": True,
            "garden": False,
            "boxroom": True,
            "swimmingPool": False,
            "isPenthouse": False,
            "isDuplex": False,
            "housingFurnitures": "unknown",
        },
        "multimedia": {
            "images": [
                {"url": "https://img4.idealista.it/s/v1/full1", "tag": "livingRoom", "width": 1500, "height": 1000},
                {"url": "https://img4.idealista.it/s/v1/full2", "tag": "kitchen", "width": 1500, "height": 1000},
            ],
            "videos": [],
        },
    }
    base.update(overrides)
    return base


class TestNormalizeIdealistaDetail:
    def test_full_mapping(self):
        n = normalize_idealista(_detail_item())
        assert n["external_id"] == "29064728"
        assert n["source"] == "idealista"
        assert n["source_url"] == "https://www.idealista.it/immobile/29064728/"
        assert n["listing_type"] == "vendita"
        assert n["description"] == "L'elegante appartamento in pieno centro storico."
        assert n["price"] == 800000
        assert n["size"] == 280
        assert n["price_per_sqm"] == 800000 // 280
        assert n["rooms"] == 8
        assert n["bathrooms"] == 2
        assert n["floor"] == 1
        assert n["address_raw"] == "Via di Calzoleria, 24"
        assert n["street_name"] == "Via di Calzoleria"
        assert n["civic_number"] == 24
        assert n["lat"] == 43.3182349
        assert n["images"] == [
            "https://img4.idealista.it/s/v1/full1",
            "https://img4.idealista.it/s/v1/full2",
        ]

    def test_rent_operation(self):
        n = normalize_idealista(_detail_item(operation="rent", price=1200))
        assert n["listing_type"] == "affitto"

    def test_detail_features_italian(self):
        n = normalize_idealista(_detail_item())
        assert n["features"] == ["ascensore", "cantina"]

    def test_detail_features_furnished_and_penthouse(self):
        item = _detail_item()
        item["moreCharacteristics"].update(
            {"housingFurnitures": "furnished", "isPenthouse": True, "lift": False, "boxroom": False}
        )
        n = normalize_idealista(item)
        assert n["features"] == ["attico", "arredato"]

    def test_postal_code_not_mistaken_for_civic(self):
        item = _detail_item()
        item["ubication"]["title"] = "Via di Calzoleria, 53100"
        n = normalize_idealista(item)
        assert n["civic_number"] is None
        assert n["street_name"] == "Via di Calzoleria"

    def test_nn_suffix_stripped(self):
        item = _detail_item()
        item["ubication"]["title"] = "Via Lombarde Nn"
        n = normalize_idealista(item)
        assert n["address_raw"] == "Via Lombarde"
        assert n["civic_number"] is None

    def test_missing_property_id_returns_none(self):
        assert normalize_idealista(_detail_item(propertyId=None, adid=None)) is None

    def test_search_shape_still_uses_legacy_path(self):
        # no moreCharacteristics -> legacy search-mode normalizer
        raw = {
            "propertyCode": "123",
            "url": "https://www.idealista.it/immobile/123/",
            "operation": "sale",
            "price": 100000,
            "address": "flat in Via Piave, 1, Siena",
            "features": {"hasTerrace": True},
            "multimedia": {"images": [{"url": "https://img/x"}]},
        }
        n = normalize_idealista(raw)
        assert n["external_id"] == "123"
        assert n["features"] == ["terrazzo"]
        assert n["address_raw"] == "Via Piave, 1, Siena"
