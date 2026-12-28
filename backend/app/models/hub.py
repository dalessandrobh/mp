"""Hub de achadinhos (`/achadinhos`): ofertas de todos os marketplaces, cliques e visitas.

Oferta Shopee nasce da seleção do MP e leva um link de canal `hub` (sub_id nosso, para a
comissão voltar por produto). Oferta de Mercado Livre/Amazon é cadastrada à mão, com o link
final do dono guardado exatamente como veio: não dá para pôr sub_id nele.

Clique e visita guardam só o hash do visitante (sem IP), como o redirect `/go/`.
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

ACTIVE = "ACTIVE"
HELD = "HELD"            # segurada: preço subiu demais, nota caiu etc. Espera o dono.
OUT_OF_STOCK = "OUT_OF_STOCK"
EXPIRED = "EXPIRED"
REMOVED = "REMOVED"


class HubOffer(Base):
    __tablename__ = "hub_offers"
    __table_args__ = (UniqueConstraint("marketplace", "affiliate_url"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    marketplace: Mapped[str] = mapped_column(Text, nullable=False)  # shopee|mercadolivre|amazon
    source: Mapped[str] = mapped_column(Text, nullable=False)       # auto | manual
    product_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("products.id"))
    affiliate_link_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("affiliate_links.id"))
    title: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str | None] = mapped_column(Text)
    price: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    original_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    rating: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    image_url: Mapped[str | None] = mapped_column(Text)
    affiliate_url: Mapped[str] = mapped_column(Text, nullable=False)
    est_commission: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=ACTIVE, index=True)
    hold_reason: Mapped[str | None] = mapped_column(Text)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_on: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now())


class HubClick(Base):
    """Clique de saída do hub: passou por `/achadinhos/go/{id}` e seguiu para o marketplace."""

    __tablename__ = "hub_clicks"
    __table_args__ = (Index("ix_hub_clicks_dedupe", "offer_id", "click_date", "visitor_hash"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    offer_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("hub_offers.id"), nullable=False, index=True)
    click_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    clicked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now())
    visitor_hash: Mapped[str | None] = mapped_column(Text)
    is_bot: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    is_unique: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")


class HubPageView(Base):
    """Visita à página do hub (só o total e o hash do visitante; nada de IP)."""

    __tablename__ = "hub_page_views"
    __table_args__ = (Index("ix_hub_page_views_dedupe", "view_date", "visitor_hash"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    view_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    viewed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now())
    visitor_hash: Mapped[str | None] = mapped_column(Text)
    is_bot: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    is_unique: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
