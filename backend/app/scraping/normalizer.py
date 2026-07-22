"""
Normalizes raw Apify output from each source into a common ListingData dict
ready to be upserted into the DB.
"""

import re
from datetime import datetime, timezone
from typing import Any

from app.matching.contrada_matcher import get_matcher


def _now() -> datetime:
    return datetime.now(tz=timezone.utc)


def _safe_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(str(value).replace(".", "").replace(",", "").strip())
    except (ValueError, TypeError):
        return None


_MAX_REALISTIC_CIVIC = 999

# Non-numeric floor codes the portals use for ground/basement levels, where
# 0 == ground floor. immobiliare (Italian): T=terra, R=rialzato/raised ground,
# A=ammezzato/mezzanine, S=seminterrato/basement. idealista (Spanish):
# bj=bajo/ground, en=entresuelo/mezzanine, ss=semisótano, st=sótano/basement.
_FLOOR_CODES = {
    "t": 0,
    "r": 0,
    "a": 0,
    "s": -1,
    "bj": 0,
    "en": 0,
    "ss": -1,
    "st": -1,
}


def _parse_floor(value: Any) -> int | None:
    """Parse a portal 'floor' field into an int where 0 == ground floor.

    Handles plain integers ("3", "-2"), the Italian/Spanish level codes above,
    and multi-floor strings ("1 - 2", "S, T", "S3") by taking the first
    recognizable token. Returns None when nothing is parseable (unknown floor
    stays NULL rather than being coerced to 0).
    """
    if value is None:
        return None
    s = str(value).strip().lower()
    if not s:
        return None
    # Plain integer (incl. negative basement levels like "-2").
    n = _safe_int(s)
    if n is not None:
        return n
    # Otherwise inspect the first token of a combined string.
    first = re.split(r"[\s,;/|-]+", s, maxsplit=1)[0]
    if first in _FLOOR_CODES:
        return _FLOOR_CODES[first]
    m = re.match(r"-?\d+", first)
    if m:
        return int(m.group())
    for code, floor in _FLOOR_CODES.items():
        if first.startswith(code):
            return floor
    return None

_IDEALISTA_TYPE_IT = {
    "flat": "Appartamento",
    "duplex": "Duplex",
    "studio": "Monolocale",
    "penthouse": "Attico",
    "chalet": "Chalet",
    "countryHouse": "Casale",
    "countryhouse": "Casale",
}


def _idealista_type_it(raw_type: str | None) -> str | None:
    if not raw_type:
        return None
    return _IDEALISTA_TYPE_IT.get(raw_type, _IDEALISTA_TYPE_IT.get(raw_type.lower(), raw_type))


def _extract_civic(address: str) -> tuple[int | None, str | None]:
    """Returns (civic_number, civic_letter) from an address string."""
    m = re.search(r",\s*(\d+)([a-zA-Z])?", address)
    if m:
        civic = int(m.group(1))
        if civic > _MAX_REALISTIC_CIVIC:
            # Not a real civic number — e.g. idealista substitutes Siena's
            # postal code (53100) here when the exact address is hidden.
            return None, None
        return civic, m.group(2)
    return None, None


def _extract_street(address: str) -> str | None:
    """Everything before the civic number (", 12"), so street names that
    themselves contain digits (e.g. "Via 24 Maggio") aren't truncated."""
    civic_match = re.search(r",\s*(\d+)([a-zA-Z])?", address)
    street = address[: civic_match.start()] if civic_match else address
    street = street.strip().rstrip(",").strip()
    return street or None


def normalize_immobiliare(raw: dict) -> dict | None:
    """
    Normalizes a listing from the memo23/immobiliare-scraper Apify actor output.
    Real items carry a flattened "_enhanced" convenience object alongside the
    deeply-nested raw payload; we read from that.
    Returns None if the item is not a valid listing.
    """
    enhanced = raw.get("_enhanced") or {}

    external_id = str(raw.get("id") or raw.get("uuid") or "")
    if not external_id:
        return None

    url = enhanced.get("listingUrl") or enhanced.get("sourceUrl") or raw.get("shareUrl") or ""
    if not url:
        return None

    contract = str(enhanced.get("contractType") or "").lower()
    listing_type = "affitto" if ("rent" in contract or "affitto" in contract) else "vendita"

    price = _safe_int(enhanced.get("priceAmount"))

    address_raw = enhanced.get("address") or ""
    civic_number, civic_letter = _extract_civic(address_raw)
    street_name = _extract_street(address_raw)

    matcher = get_matcher()
    match = matcher.match(address_raw) if address_raw else None
    contrada = match.contrada if match else None
    confidence = match.confidence if match else "none"
    contrada_candidates = match.candidates if match else []

    images = [i for i in (enhanced.get("photoUrls") or []) if i]

    size = _safe_int(enhanced.get("surfaceSqm"))
    price_per_sqm = _safe_int(enhanced.get("pricePerSqm")) or (
        price // size if price and size and size > 0 else None
    )

    description = enhanced.get("descriptionText")
    if not description and isinstance(raw.get("description"), dict):
        description = raw["description"].get("content")

    return {
        "external_id": external_id,
        "source": "immobiliare",
        "source_url": url,
        "listing_type": listing_type,
        "title": enhanced.get("propertyType") or raw.get("title"),
        "description": description,
        "price": price,
        "price_per_sqm": price_per_sqm,
        "size": size,
        "rooms": _safe_int(enhanced.get("rooms")),
        "bathrooms": _safe_int(enhanced.get("bathrooms")),
        "floor": _parse_floor(enhanced.get("floor")),
        "floor_total": _safe_int(enhanced.get("totalBuildingFloors")),
        "address_raw": address_raw,
        "street_name": street_name,
        "civic_number": civic_number,
        "civic_letter": civic_letter,
        "contrada": contrada,
        "contrada_confidence": confidence,
        "contrada_candidates": contrada_candidates,
        "lat": enhanced.get("latitude"),
        "lng": enhanced.get("longitude"),
        "images": images[:10],
        "features": list(enhanced.get("amenities") or enhanced.get("featuresTags") or []),
        "raw_data": raw,
        "scraped_at": _now(),
    }


# idealista's `features` dict uses camelCase boolean flags; map them to the
# same readable Italian labels immobiliare's amenities use. Unknown flags fall
# back to a humanized form of the key ("hasCentralHeating" -> "central heating")
# so nothing unreadable leaks into the UI.
_IDEALISTA_FEATURE_LABELS = {
    "hasAirConditioning": "aria condizionata",
    "hasTerrace": "terrazzo",
    "hasGarden": "giardino",
    "hasSwimmingPool": "piscina",
    "hasBoxRoom": "cantina",
    "hasDoubleBathroom": "doppi servizi",
    "hasStorageRoom": "ripostiglio",
    "hasBalcony": "balcone",
    "hasLift": "ascensore",
    "hasParkingSpace": "posto auto",
    "isFurnished": "arredato",
}


def _humanize_flag(key: str) -> str:
    """"hasCentralHeating" -> "central heating"."""
    key = re.sub(r"^(has|is)(?=[A-Z])", "", key)
    return re.sub(r"(?<!^)(?=[A-Z])", " ", key).lower().strip()


def _idealista_features(raw: dict) -> list[str]:
    """Readable feature labels from idealista's boolean flags — the `features`
    dict plus the top-level `hasLift` and `parkingSpace` fields."""
    features_raw = raw.get("features") or {}
    if not isinstance(features_raw, dict):
        # legacy/list payloads: pass labels through, but translate any stray
        # camelCase flag strings ("hasAirConditioning") that ended up stored
        return [
            _IDEALISTA_FEATURE_LABELS.get(f) or (_humanize_flag(f) if re.match(r"^(has|is)[A-Z]", f) else f)
            for f in map(str, features_raw)
        ]

    labels = [
        _IDEALISTA_FEATURE_LABELS.get(key) or _humanize_flag(key)
        for key, value in features_raw.items()
        if value
    ]
    if raw.get("hasLift"):
        labels.append("ascensore")
    parking = raw.get("parkingSpace")
    if isinstance(parking, dict) and parking.get("hasParkingSpace"):
        labels.append("posto auto")
    return labels


# detailMode features live in `moreCharacteristics` as plain booleans with yet
# another naming scheme; same Italian vocabulary as the search-mode map above.
_IDEALISTA_DETAIL_FEATURE_LABELS = {
    "lift": "ascensore",
    "garden": "giardino",
    "swimmingPool": "piscina",
    "boxroom": "cantina",
    "isPenthouse": "attico",
    "isDuplex": "duplex",
    "isInTopFloor": "ultimo piano",
}


def _clean_detail_address(title: str) -> str:
    """ubication.title as seen live: "Via di Calzoleria, 24" (fine),
    "Via di Calzoleria, 53100" (postal code where the civic would be),
    "Via Lombarde Nn" ("Nn" = no number). Strip the junk so the civic
    extractor doesn't read a CAP as a house number."""
    title = re.sub(r"\s+Nn\b", "", title).strip()
    civic_match = re.search(r",\s*(\d+)\s*$", title)
    if civic_match and int(civic_match.group(1)) > 999:
        title = title[: civic_match.start()].strip()
    return title


def _normalize_idealista_detail(raw: dict) -> dict | None:
    """Normalizes a detailMode item (actor input `detailMode: true`): full-res
    images, native-Italian description, `ubication`/`moreCharacteristics`
    instead of the search payload's flat fields."""
    external_id = str(raw.get("propertyId") or raw.get("adid") or "")
    if not external_id:
        return None

    chars = raw.get("moreCharacteristics") or {}
    ubication = raw.get("ubication") or {}

    operation = str(raw.get("operation") or "").lower()
    listing_type = "affitto" if "rent" in operation or "affitto" in operation else "vendita"

    price = _safe_int(raw.get("price")) or _safe_int((raw.get("priceInfo") or {}).get("amount"))
    size = _safe_int(chars.get("constructedArea"))
    price_per_sqm = price // size if price and size and size > 0 else None

    address_raw = _clean_detail_address(str(ubication.get("title") or ""))
    civic_number, civic_letter = _extract_civic(address_raw)
    street_name = _extract_street(address_raw)

    matcher = get_matcher()
    match = matcher.match(address_raw) if address_raw else None

    images_raw = (raw.get("multimedia") or {}).get("images") or []
    images = [img.get("url", "") for img in images_raw if isinstance(img, dict)]
    images = [i for i in images if i]

    features = [
        label
        for key, label in _IDEALISTA_DETAIL_FEATURE_LABELS.items()
        if chars.get(key)
    ]
    if chars.get("housingFurnitures") == "furnished":
        features.append("arredato")

    return {
        "external_id": external_id,
        "source": "idealista",
        "source_url": f"https://www.idealista.it/immobile/{external_id}/",
        "listing_type": listing_type,
        "title": _idealista_type_it((raw.get("detailedType") or {}).get("typology"))
        or _idealista_type_it(raw.get("extendedPropertyType")),
        "description": raw.get("propertyComment"),
        "price": price,
        "price_per_sqm": price_per_sqm,
        "size": size,
        "rooms": _safe_int(chars.get("roomNumber")),
        "bathrooms": _safe_int(chars.get("bathNumber")),
        "floor": _parse_floor(chars.get("floor")),
        "floor_total": None,
        "address_raw": address_raw,
        "street_name": street_name,
        "civic_number": civic_number,
        "civic_letter": civic_letter,
        "contrada": match.contrada if match else None,
        "contrada_confidence": match.confidence if match else "none",
        "contrada_candidates": match.candidates if match else [],
        "lat": ubication.get("latitude"),
        "lng": ubication.get("longitude"),
        "images": images[:10],
        "features": features,
        "raw_data": raw,
        "scraped_at": _now(),
    }


def normalize_idealista(raw: dict) -> dict | None:
    """
    Normalizes a listing from the dz_omar/idealista-scraper-api Apify actor output.
    Dispatches on payload shape: detailMode items carry `moreCharacteristics`,
    search items don't. The search branch stays for stored raw_data and as a
    rollback path if detailMode is ever turned off.
    """
    if raw.get("error"):
        return None

    if "moreCharacteristics" in raw:
        return _normalize_idealista_detail(raw)

    external_id = str(raw.get("propertyCode") or "")
    if not external_id:
        return None

    url = raw.get("url") or ""
    if not url:
        return None

    operation = raw.get("operation") or ""
    listing_type = "affitto" if "rent" in operation.lower() or "affitto" in operation.lower() else "vendita"

    price = _safe_int(raw.get("price"))
    size = _safe_int(raw.get("size"))
    price_per_sqm = _safe_int(raw.get("priceByArea")) or (
        price // size if price and size and size > 0 else None
    )

    address_raw = raw.get("address") or raw.get("district") or ""
    # idealista's "address" is actually the listing title (e.g. "4 room flat in
    # Via Piave, 1, Fuori Porta Camollia, Siena") — strip the leading property
    # description so what we store is just the address part.
    address_raw = re.sub(r"^.*?\bin\b\s+", "", address_raw, count=1)
    civic_number, civic_letter = _extract_civic(address_raw)
    street_name = _extract_street(address_raw)

    matcher = get_matcher()
    match = matcher.match(address_raw) if address_raw else None
    contrada = match.contrada if match else None
    confidence = match.confidence if match else "none"
    contrada_candidates = match.candidates if match else []

    images_raw = (raw.get("multimedia") or {}).get("images") or []
    images = [img.get("url", "") for img in images_raw if isinstance(img, dict)]
    images = [i for i in images if i]

    features = _idealista_features(raw)

    return {
        "external_id": external_id,
        "source": "idealista",
        "source_url": url,
        "listing_type": listing_type,
        "title": _idealista_type_it(raw.get("propertyType"))
        or _idealista_type_it((raw.get("detailedType") or {}).get("typology")),
        "description": raw.get("description"),
        "price": price,
        "price_per_sqm": price_per_sqm,
        "size": size,
        "rooms": _safe_int(raw.get("rooms")),
        "bathrooms": _safe_int(raw.get("bathrooms")),
        "floor": _parse_floor(raw.get("floor")),
        "floor_total": None,
        "address_raw": address_raw,
        "street_name": street_name,
        "civic_number": civic_number,
        "civic_letter": civic_letter,
        "contrada": contrada,
        "contrada_confidence": confidence,
        "contrada_candidates": contrada_candidates,
        "lat": raw.get("latitude"),
        "lng": raw.get("longitude"),
        "images": images[:10],
        "features": features,
        "raw_data": raw,
        "scraped_at": _now(),
    }


NORMALIZERS = {
    "immobiliare": normalize_immobiliare,
    "idealista": normalize_idealista,
}
