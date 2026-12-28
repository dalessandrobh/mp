"""hub de achadinhos: ofertas, cliques de saída e visitas

Revision ID: f7b8c9d0e1f2
Revises: e6f7a8b9c0d1
Create Date: 2026-12-28 18:00:00.000000+00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f7b8c9d0e1f2"
down_revision: str | None = "e6f7a8b9c0d1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NOW = sa.func.now()


def upgrade() -> None:
    op.create_table(
        "hub_offers",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("marketplace", sa.Text, nullable=False),
        sa.Column("source", sa.Text, nullable=False),
        sa.Column("product_id", sa.BigInteger, sa.ForeignKey("products.id")),
        sa.Column("affiliate_link_id", sa.BigInteger, sa.ForeignKey("affiliate_links.id")),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("category", sa.Text),
        sa.Column("price", sa.Numeric(14, 2)),
        sa.Column("original_price", sa.Numeric(14, 2)),
        sa.Column("rating", sa.Numeric(3, 2)),
        sa.Column("image_url", sa.Text),
        sa.Column("affiliate_url", sa.Text, nullable=False),
        sa.Column("est_commission", sa.Numeric(12, 2)),
        sa.Column("status", sa.Text, nullable=False, server_default="ACTIVE"),
        sa.Column("hold_reason", sa.Text),
        sa.Column("checked_at", sa.DateTime(timezone=True)),
        sa.Column("expires_on", sa.Date),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.UniqueConstraint("marketplace", "affiliate_url",
                            name="uq_hub_offers_marketplace_affiliate_url"),
    )
    op.create_index("ix_hub_offers_status", "hub_offers", ["status"])

    op.create_table(
        "hub_clicks",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("offer_id", sa.BigInteger, sa.ForeignKey("hub_offers.id"), nullable=False),
        sa.Column("click_date", sa.Date, nullable=False),
        sa.Column("clicked_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("visitor_hash", sa.Text),
        sa.Column("is_bot", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("is_unique", sa.Boolean, nullable=False, server_default="true"),
    )
    op.create_index("ix_hub_clicks_offer_id", "hub_clicks", ["offer_id"])
    op.create_index("ix_hub_clicks_click_date", "hub_clicks", ["click_date"])
    op.create_index("ix_hub_clicks_dedupe", "hub_clicks",
                    ["offer_id", "click_date", "visitor_hash"])

    op.create_table(
        "hub_page_views",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("view_date", sa.Date, nullable=False),
        sa.Column("viewed_at", sa.DateTime(timezone=True), nullable=False, server_default=NOW),
        sa.Column("visitor_hash", sa.Text),
        sa.Column("is_bot", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("is_unique", sa.Boolean, nullable=False, server_default="true"),
    )
    op.create_index("ix_hub_page_views_view_date", "hub_page_views", ["view_date"])
    op.create_index("ix_hub_page_views_dedupe", "hub_page_views", ["view_date", "visitor_hash"])

    for table in ("hub_offers", "hub_clicks", "hub_page_views"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_table("hub_page_views")
    op.drop_table("hub_clicks")
    op.drop_table("hub_offers")
