"""esteira de teste paga: rodadas, produtos testados e números diários

Revision ID: a1b2c3d4e5f6
Revises: c9d1e3f5a7b8
Create Date: 2026-12-15 12:00:00.000000+00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a1b2c3d4e5f6"
down_revision: str | None = "c9d1e3f5a7b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "paid_test_rounds",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("started_on", sa.Date, nullable=False),
        sa.Column("ended_on", sa.Date),
        sa.Column("target_size", sa.Integer, nullable=False, server_default="10"),
        sa.Column("status", sa.Text, nullable=False, server_default="OPEN"),
        sa.Column("notes", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
    )
    op.create_table(
        "paid_test_items",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("round_id", sa.BigInteger, sa.ForeignKey("paid_test_rounds.id"),
                  nullable=False),
        sa.Column("product_id", sa.BigInteger, sa.ForeignKey("products.id"), nullable=False),
        sa.Column("started_on", sa.Date, nullable=False),
        sa.Column("ended_on", sa.Date),
        sa.Column("entry_price", sa.Numeric(14, 2)),
        sa.Column("est_commission", sa.Numeric(12, 2)),
        sa.Column("out_of_stock", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("price_increased", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("status", sa.Text, nullable=False, server_default="ACTIVE"),
        sa.Column("owner_decision", sa.Text),
        sa.Column("decision_reason", sa.Text),
        sa.Column("decided_by", sa.Text),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.UniqueConstraint("round_id", "product_id"),
    )
    op.create_table(
        "paid_test_daily",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("item_id", sa.BigInteger, sa.ForeignKey("paid_test_items.id"), nullable=False),
        sa.Column("day", sa.Date, nullable=False),
        sa.Column("impressions", sa.Integer, nullable=False, server_default="0"),
        sa.Column("spend", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("clicks", sa.Integer, nullable=False, server_default="0"),
        sa.Column("sales", sa.Integer, nullable=False, server_default="0"),
        sa.Column("real_commission", sa.Numeric(12, 2)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.UniqueConstraint("item_id", "day"),
    )
    for table in ("paid_test_rounds", "paid_test_items", "paid_test_daily"):
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;")


def downgrade() -> None:
    op.drop_table("paid_test_daily")
    op.drop_table("paid_test_items")
    op.drop_table("paid_test_rounds")
