"""medição por pin: preço, comissão estimada, board, tema, link; cliques e vendas importados

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-20 12:00:00.000000+00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d4e5f6a7b8c9"
down_revision: str | None = "c3d4e5f6a7b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "pin_measurements",
        sa.Column("creative_id", sa.BigInteger, sa.ForeignKey("creatives.id"),
                  primary_key=True),
        sa.Column("product_id", sa.BigInteger, sa.ForeignKey("products.id"), nullable=False),
        sa.Column("day", sa.Date, nullable=False),
        sa.Column("price", sa.Numeric(14, 2)),
        sa.Column("est_commission", sa.Numeric(12, 2)),
        sa.Column("board", sa.Text),
        sa.Column("theme", sa.Text, nullable=False),
        sa.Column("link", sa.Text),
        sa.Column("outbound_clicks", sa.Integer),
        sa.Column("sales", sa.Integer),
        sa.Column("real_commission", sa.Numeric(12, 2)),
        sa.Column("imported_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
    )
    op.execute("ALTER TABLE pin_measurements ENABLE ROW LEVEL SECURITY")
    op.create_index("ix_pin_measurements_theme", "pin_measurements", ["theme"])


def downgrade() -> None:
    op.drop_index("ix_pin_measurements_theme", table_name="pin_measurements")
    op.drop_table("pin_measurements")
