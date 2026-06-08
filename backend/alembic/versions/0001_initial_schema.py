"""Initial schema

Revision ID: 0001
Revises:
Create Date: 2026-05-12
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ENUM, JSONB, UUID

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create enum types explicitly before CREATE TABLE so asyncpg doesn't auto-create
    # them mid-transaction (which can leave zombie types on partial failure).
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE listing_source AS ENUM ('immobiliare', 'idealista');
        EXCEPTION WHEN duplicate_object THEN NULL;
        END $$;
    """)
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE listing_type AS ENUM ('vendita', 'affitto');
        EXCEPTION WHEN duplicate_object THEN NULL;
        END $$;
    """)
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE contrada_confidence AS ENUM ('certain', 'probable', 'uncertain', 'none');
        EXCEPTION WHEN duplicate_object THEN NULL;
        END $$;
    """)

    op.create_table(
        "listings",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("external_id", sa.String(255), nullable=False),
        sa.Column("source", ENUM("immobiliare", "idealista", name="listing_source", create_type=False), nullable=False),
        sa.Column("source_url", sa.Text, nullable=False),
        sa.Column("listing_type", ENUM("vendita", "affitto", name="listing_type", create_type=False), nullable=False),
        sa.Column("title", sa.Text),
        sa.Column("description", sa.Text),
        sa.Column("price", sa.Integer),
        sa.Column("price_per_sqm", sa.Integer),
        sa.Column("size", sa.Integer),
        sa.Column("rooms", sa.Integer),
        sa.Column("bathrooms", sa.Integer),
        sa.Column("floor", sa.Integer),
        sa.Column("floor_total", sa.Integer),
        sa.Column("address_raw", sa.Text),
        sa.Column("street_name", sa.String(255)),
        sa.Column("civic_number", sa.Integer),
        sa.Column("civic_letter", sa.String(1)),
        sa.Column("contrada", sa.String(100)),
        sa.Column("contrada_confidence", ENUM("certain", "probable", "uncertain", "none", name="contrada_confidence", create_type=False), server_default="none"),
        sa.Column("lat", sa.Numeric(9, 6)),
        sa.Column("lng", sa.Numeric(9, 6)),
        sa.Column("images", JSONB, server_default="[]"),
        sa.Column("features", JSONB, server_default="[]"),
        sa.Column("raw_data", JSONB),
        sa.Column("scraped_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("is_active", sa.Boolean, server_default="true"),
        sa.UniqueConstraint("external_id", "source", name="uq_listing_external_source"),
    )
    op.create_index("idx_listings_active", "listings", ["is_active"])
    op.execute(
        "CREATE INDEX idx_listings_contrada ON listings(contrada) WHERE is_active = TRUE"
    )
    op.execute(
        "CREATE INDEX idx_listings_type ON listings(listing_type) WHERE is_active = TRUE"
    )
    op.execute(
        "CREATE INDEX idx_listings_price ON listings(price) WHERE is_active = TRUE"
    )

    op.create_table(
        "scraping_runs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("source", ENUM("immobiliare", "idealista", name="listing_source", create_type=False), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(50), server_default="running"),
        sa.Column("listings_found", sa.Integer, server_default="0"),
        sa.Column("listings_new", sa.Integer, server_default="0"),
        sa.Column("listings_updated", sa.Integer, server_default="0"),
        sa.Column("listings_deactivated", sa.Integer, server_default="0"),
        sa.Column("error_message", sa.Text),
    )


def downgrade() -> None:
    op.drop_table("scraping_runs")
    op.drop_table("listings")
    op.execute("DROP TYPE IF EXISTS contrada_confidence")
    op.execute("DROP TYPE IF EXISTS listing_type")
    op.execute("DROP TYPE IF EXISTS listing_source")
