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


def _extract_civic(address: str) -> tuple[int | None, str | None]:
    """Returns (civic_number, civic_letter) from an address string."""
    m = re.search(r",\s*(\d+)([a-zA-Z])?", address)
    if m:
        return int(m.group(1)), m.group(2)
    return None, None


def _extract_street(address: str) -> str | None:
    m = re.match(r"^([^,\d]+)", address.strip())
    if m:
        return m.group(1).strip().rstrip(",").strip()
    return None


def normalize_immobiliare(raw: dict) -> dict | None:
    """
    Normalizes a listing from igolaizola/immobiliare-it-scraper output.
    Returns None if the item is not a valid listing.
    """
    external_id = str(raw.get("id") or raw.get("realEstateId") or "")
    if not external_id:
        return None

    url = raw.get("url") or raw.get("seoUrl") or ""
    if not url:
        return None

    listing_type = "affitto" if "affitto" in url.lower() else "vendita"

    price_raw = raw.get("price") or raw.get("priceValue") or 0
    price = _safe_int(price_raw)

    address_raw = raw.get("address") or raw.get("location") or ""
    civic_number, civic_letter = _extract_civic(address_raw)
    street_name = _extract_street(address_raw)

    matcher = get_matcher()
    match = matcher.match(address_raw) if address_raw else None
    contrada = match.contrada if match else None
    confidence = match.confidence if match else "none"

    images_raw = raw.get("images") or raw.get("photos") or []
    images = [img.get("url") or img if isinstance(img, str) else img.get("src", "") for img in images_raw]
    images = [i for i in images if i]

    size = _safe_int(raw.get("surfaceValue") or raw.get("size") or raw.get("surface"))
    price_per_sqm = (price // size) if price and size and size > 0 else None

    return {
        "external_id": external_id,
        "source": "immobiliare",
        "source_url": url,
        "listing_type": listing_type,
        "title": raw.get("title") or raw.get("typologyGALabel"),
        "description": raw.get("description"),
        "price": price,
        "price_per_sqm": price_per_sqm,
        "size": size,
        "rooms": _safe_int(raw.get("roomsValue") or raw.get("rooms")),
        "bathrooms": _safe_int(raw.get("bathrooms") or raw.get("bathroomsValue")),
        "floor": _safe_int(raw.get("floorValue") or raw.get("floor")),
        "floor_total": _safe_int(raw.get("floorTotalValue") or raw.get("floorTotal")),
        "address_raw": address_raw,
        "street_name": street_name,
        "civic_number": civic_number,
        "civic_letter": civic_letter,
        "contrada": contrada,
        "contrada_confidence": confidence,
        "lat": raw.get("latitude"),
        "lng": raw.get("longitude"),
        "images": images[:10],
        "features": raw.get("features") or [],
        "raw_data": raw,
        "scraped_at": _now(),
    }


def normalize_idealista(raw: dict) -> dict | None:
    """
    Normalizes a listing from makework36/idealista-scraper output.
    """
    external_id = str(raw.get("propertyCode") or raw.get("id") or "")
    if not external_id:
        return None

    url = raw.get("url") or ""
    if not url:
        return None

    operation = raw.get("operation") or ""
    listing_type = "affitto" if "rent" in operation.lower() or "affitto" in operation.lower() else "vendita"

    price = _safe_int(raw.get("price"))
    size = _safe_int(raw.get("size"))
    price_per_sqm = (price // size) if price and size and size > 0 else None

    address_raw = raw.get("address") or raw.get("location") or raw.get("district") or ""
    civic_number, civic_letter = _extract_civic(address_raw)
    street_name = _extract_street(address_raw)

    matcher = get_matcher()
    match = matcher.match(address_raw) if address_raw else None
    contrada = match.contrada if match else None
    confidence = match.confidence if match else "none"

    images_raw = raw.get("images") or raw.get("multimedia", {}).get("images") or []
    images = [img.get("url") or img if isinstance(img, str) else "" for img in images_raw]
    images = [i for i in images if i]

    return {
        "external_id": external_id,
        "source": "idealista",
        "source_url": url,
        "listing_type": listing_type,
        "title": raw.get("propertyType") or raw.get("typology"),
        "description": raw.get("description"),
        "price": price,
        "price_per_sqm": price_per_sqm,
        "size": size,
        "rooms": _safe_int(raw.get("rooms")),
        "bathrooms": _safe_int(raw.get("bathrooms")),
        "floor": _safe_int(raw.get("floor")),
        "floor_total": None,
        "address_raw": address_raw,
        "street_name": street_name,
        "civic_number": civic_number,
        "civic_letter": civic_letter,
        "contrada": contrada,
        "contrada_confidence": confidence,
        "lat": raw.get("latitude"),
        "lng": raw.get("longitude"),
        "images": images[:10],
        "features": raw.get("features") or [],
        "raw_data": raw,
        "scraped_at": _now(),
    }


NORMALIZERS = {
    "immobiliare": normalize_immobiliare,
    "idealista": normalize_idealista,
}
