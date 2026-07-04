"""Description translation cache

Revision ID: 0004
Revises: 0003
Create Date: 2026-07-03
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "description_translation_cache",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("text_hash", sa.String(64), nullable=False),
        sa.Column("original_text", sa.Text, nullable=False),
        sa.Column("translated_text", sa.Text, nullable=False),
        sa.Column("source_model", sa.String(100)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("text_hash", name="uq_description_translation_cache_hash"),
    )


def downgrade() -> None:
    op.drop_table("description_translation_cache")
