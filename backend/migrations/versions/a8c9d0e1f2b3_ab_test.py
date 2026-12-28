"""teste produto direto x hub: testes, atribuições e origem dos cliques do hub

Revision ID: a8c9d0e1f2b3
Revises: f7b8c9d0e1f2
Create Date: 2026-12-28 21:00:00.000000+00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a8c9d0e1f2b3"
down_revision: str | None = "f7b8c9d0e1f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("hub_clicks", sa.Column("source", sa.Text))
    op.add_column("hub_page_views", sa.Column("source", sa.Text))
    op.create_table(
        "ab_tests",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("family", sa.Text, nullable=False),
        sa.Column("started_on", sa.Date, nullable=False),
        sa.Column("min_days", sa.Integer, nullable=False, server_default="7"),
        sa.Column("status", sa.Text, nullable=False, server_default="OPEN"),
        sa.Column("closed_on", sa.Date),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
    )
    op.create_index("ix_ab_tests_status", "ab_tests", ["status"])
    op.create_table(
        "ab_assignments",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("test_id", sa.BigInteger, sa.ForeignKey("ab_tests.id"), nullable=False),
        sa.Column("day", sa.Date, nullable=False),
        sa.Column("pair_no", sa.Integer, nullable=False, server_default="1"),
        sa.Column("product_id", sa.BigInteger, sa.ForeignKey("products.id"), nullable=False),
        sa.Column("grp", sa.Text, nullable=False),
        sa.Column("theme", sa.Text, nullable=False),
        sa.Column("price", sa.Numeric(14, 2)),
        sa.Column("est_commission", sa.Numeric(12, 2)),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("pair_quality", sa.Text, nullable=False),
        sa.Column("link", sa.Text),
        sa.Column("sheet_written_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.UniqueConstraint("test_id", "product_id", name="uq_ab_assignments_test_id_product_id"),
        sa.UniqueConstraint("test_id", "day", "pair_no", "grp",
                            name="uq_ab_assignments_test_id_day_pair_no_grp"),
    )
    for table in ("ab_tests", "ab_assignments"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_table("ab_assignments")
    op.drop_table("ab_tests")
    op.drop_column("hub_page_views", "source")
    op.drop_column("hub_clicks", "source")
