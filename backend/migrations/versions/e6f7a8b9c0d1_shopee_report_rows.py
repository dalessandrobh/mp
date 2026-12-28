"""relatório da Shopee importado: cliques, pedidos e comissão por dia e sub_id

Revision ID: e6f7a8b9c0d1
Revises: d4e5f6a7b8c9
Create Date: 2026-12-28 12:00:00.000000+00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e6f7a8b9c0d1"
down_revision: str | None = "d4e5f6a7b8c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "shopee_report_rows",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("day", sa.Date, nullable=False),
        sa.Column("sub_id", sa.Text, nullable=False, server_default=""),
        sa.Column("channel", sa.Text),
        sa.Column("product_id", sa.BigInteger),
        sa.Column("clicks", sa.Integer, nullable=False, server_default="0"),
        sa.Column("orders", sa.Integer, nullable=False, server_default="0"),
        sa.Column("commission", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.UniqueConstraint("day", "sub_id", name="uq_shopee_report_rows_day_sub_id"),
    )
    op.execute("ALTER TABLE shopee_report_rows ENABLE ROW LEVEL SECURITY")
    op.create_index("ix_shopee_report_rows_day", "shopee_report_rows", ["day"])


def downgrade() -> None:
    op.drop_index("ix_shopee_report_rows_day", table_name="shopee_report_rows")
    op.drop_table("shopee_report_rows")
