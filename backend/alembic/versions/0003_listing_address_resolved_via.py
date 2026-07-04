"""Track whether a listing's address/contrada came from the LLM or regex fallback

Revision ID: 0003
Revises: 0002
Create Date: 2026-07-03
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "listings",
        sa.Column("address_resolved_via", sa.String(10), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("listings", "address_resolved_via")
