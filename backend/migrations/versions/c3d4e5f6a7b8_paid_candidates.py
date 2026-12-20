"""teste pago só para Mercado Livre e Amazon: candidatos cadastrados à mão

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-12-17 12:00:00.000000+00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c3d4e5f6a7b8"
down_revision: str | None = "b2c3d4e5f6a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "paid_candidates",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("marketplace", sa.Text, nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("category", sa.Text),
        sa.Column("reference_price", sa.Numeric(14, 2), nullable=False),
        sa.Column("original_price", sa.Numeric(14, 2)),
        sa.Column("commission_pct", sa.Numeric(6, 2), nullable=False),
        sa.Column("affiliate_url", sa.Text, nullable=False),
        sa.Column("image_url", sa.Text),
        sa.Column("rating", sa.Numeric(3, 2)),
        sa.Column("rating_count", sa.Integer),
        sa.Column("out_of_stock", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
    )
    op.execute("ALTER TABLE paid_candidates ENABLE ROW LEVEL SECURITY")
    op.add_column("paid_test_items", sa.Column(
        "candidate_id", sa.BigInteger, sa.ForeignKey("paid_candidates.id")))
    op.alter_column("paid_test_items", "product_id", nullable=True)
    op.drop_constraint("uq_paid_test_items_round_id_product_id", "paid_test_items",
                       type_="unique")
    op.create_unique_constraint("uq_paid_test_items_round_id_candidate_id",
                                "paid_test_items", ["round_id", "candidate_id"])


def downgrade() -> None:
    op.drop_constraint("uq_paid_test_items_round_id_candidate_id", "paid_test_items",
                       type_="unique")
    op.create_unique_constraint("uq_paid_test_items_round_id_product_id",
                                "paid_test_items", ["round_id", "product_id"])
    op.alter_column("paid_test_items", "product_id", nullable=False)
    op.drop_column("paid_test_items", "candidate_id")
    op.drop_table("paid_candidates")
