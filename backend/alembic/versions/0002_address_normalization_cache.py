"""Address normalization cache

Revision ID: 0002
Revises: 0001
Create Date: 2026-07-03
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "address_normalization_cache",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("address_raw", sa.Text, nullable=False),
        sa.Column("address_raw_hash", sa.String(64), nullable=False),
        sa.Column("street_name", sa.String(255)),
        sa.Column("civic_number", sa.Integer),
        sa.Column("civic_letter", sa.String(1)),
        sa.Column("source_model", sa.String(100)),
        sa.Column("resolved", sa.Boolean, server_default="true"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("address_raw_hash", name="uq_address_normalization_cache_hash"),
    )


def downgrade() -> None:
    op.drop_table("address_normalization_cache")
