"""Add listings.quality_score for the "best" sort

Revision ID: 0006
Revises: 0005
Create Date: 2026-07-22
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: Union[str, None] = "0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("listings", sa.Column("quality_score", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("listings", "quality_score")
