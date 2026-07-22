import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Float,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base

ListingSource = Enum("immobiliare", "idealista", name="listing_source")
ListingType = Enum("vendita", "affitto", name="listing_type")
ContradaConfidence = Enum("certain", "probable", "uncertain", "none", name="contrada_confidence")


class Listing(Base):
    __tablename__ = "listings"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    source: Mapped[str] = mapped_column(ListingSource, nullable=False)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    listing_type: Mapped[str] = mapped_column(ListingType, nullable=False)

    title: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    price: Mapped[int | None] = mapped_column(Integer)
    price_per_sqm: Mapped[int | None] = mapped_column(Integer)
    size: Mapped[int | None] = mapped_column(Integer)
    rooms: Mapped[int | None] = mapped_column(Integer)
    bathrooms: Mapped[int | None] = mapped_column(Integer)
    floor: Mapped[int | None] = mapped_column(Integer)
    floor_total: Mapped[int | None] = mapped_column(Integer)

    address_raw: Mapped[str | None] = mapped_column(Text)
    street_name: Mapped[str | None] = mapped_column(String(255))
    civic_number: Mapped[int | None] = mapped_column(Integer)
    civic_letter: Mapped[str | None] = mapped_column(String(1))

    contrada: Mapped[str | None] = mapped_column(String(100))
    contrada_confidence: Mapped[str] = mapped_column(ContradaConfidence, default="none")
    address_resolved_via: Mapped[str | None] = mapped_column(String(10))
    contrada_candidates: Mapped[list[str]] = mapped_column(
        ARRAY(String), nullable=False, default=list, server_default="{}"
    )

    quality_score: Mapped[float | None] = mapped_column(Float)

    lat: Mapped[float | None] = mapped_column(Numeric(9, 6))
    lng: Mapped[float | None] = mapped_column(Numeric(9, 6))

    images: Mapped[list] = mapped_column(JSONB, default=list)
    features: Mapped[list] = mapped_column(JSONB, default=list)
    raw_data: Mapped[dict | None] = mapped_column(JSONB)

    scraped_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    __table_args__ = (
        UniqueConstraint("external_id", "source", name="uq_listing_external_source"),
        Index("idx_listings_contrada", "contrada", postgresql_where="is_active = TRUE"),
        Index("idx_listings_type", "listing_type", postgresql_where="is_active = TRUE"),
        Index("idx_listings_price", "price", postgresql_where="is_active = TRUE"),
        Index("idx_listings_active", "is_active"),
    )


class AddressNormalizationCache(Base):
    __tablename__ = "address_normalization_cache"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    address_raw: Mapped[str] = mapped_column(Text, nullable=False)
    address_raw_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    street_name: Mapped[str | None] = mapped_column(String(255))
    civic_number: Mapped[int | None] = mapped_column(Integer)
    civic_letter: Mapped[str | None] = mapped_column(String(1))

    source_model: Mapped[str | None] = mapped_column(String(100))
    resolved: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("address_raw_hash", name="uq_address_normalization_cache_hash"),
    )


class DescriptionTranslationCache(Base):
    __tablename__ = "description_translation_cache"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    text_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    original_text: Mapped[str] = mapped_column(Text, nullable=False)
    translated_text: Mapped[str] = mapped_column(Text, nullable=False)

    source_model: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("text_hash", name="uq_description_translation_cache_hash"),
    )


class ScrapingRun(Base):
    __tablename__ = "scraping_runs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source: Mapped[str] = mapped_column(ListingSource, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(50), default="running")
    listings_found: Mapped[int] = mapped_column(Integer, default=0)
    listings_new: Mapped[int] = mapped_column(Integer, default=0)
    listings_updated: Mapped[int] = mapped_column(Integer, default=0)
    listings_deactivated: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(Text)
