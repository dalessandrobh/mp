"""espelho do status da planilha por pin (o MP só lê a planilha)

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-15 15:00:00.000000+00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b2c3d4e5f6a7"
down_revision: str | None = "a1b2c3d4e5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "pin_sheet_state",
        sa.Column("creative_id", sa.BigInteger, sa.ForeignKey("creatives.id"),
                  primary_key=True),
        sa.Column("row_number", sa.Integer, nullable=False),
        sa.Column("sheet_status", sa.Text, nullable=False),
        sa.Column("post_url", sa.Text),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
    )
    op.execute("ALTER TABLE public.pin_sheet_state ENABLE ROW LEVEL SECURITY;")


def downgrade() -> None:
    op.drop_table("pin_sheet_state")
