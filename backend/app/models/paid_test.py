"""Esteira de teste de produtos na campanha paga: rodadas, produtos testados e números diários.

Os números diários são lançados à mão (ou importados): o MP ainda não lê o Pinterest Ads.
O MP só recomenda; quem decide (fica/sai/escala) é o dono, e a decisão fica gravada.
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class PaidCandidate(Base):
    """Produto de Mercado Livre ou Amazon cadastrado à mão para o teste pago.

    O link de afiliado é gerado pelo dono FORA do MP e guardado exatamente como veio: o destino
    do anúncio é esse link, sem encurtar, sem limpar, sem reescrever.
    """

    __tablename__ = "paid_candidates"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    marketplace: Mapped[str] = mapped_column(Text, nullable=False)   # mercadolivre | amazon
    title: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str | None] = mapped_column(Text)
    reference_price: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    original_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    commission_pct: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    affiliate_url: Mapped[str] = mapped_column(Text, nullable=False)
    image_url: Mapped[str | None] = mapped_column(Text)
    rating: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    rating_count: Mapped[int | None] = mapped_column(Integer)
    out_of_stock: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class PaidTestRound(Base):
    __tablename__ = "paid_test_rounds"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    started_on: Mapped[date] = mapped_column(Date, nullable=False)
    ended_on: Mapped[date | None] = mapped_column(Date)
    target_size: Mapped[int] = mapped_column(Integer, nullable=False, server_default="10")
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="OPEN")
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class PaidTestItem(Base):
    __tablename__ = "paid_test_items"
    __table_args__ = (UniqueConstraint("round_id", "candidate_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    round_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("paid_test_rounds.id"), nullable=False
    )
    # Shopee não entra em teste pago: product_id ficou só por histórico e é sempre nulo agora.
    product_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("products.id"))
    candidate_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("paid_candidates.id"))
    started_on: Mapped[date] = mapped_column(Date, nullable=False)
    ended_on: Mapped[date | None] = mapped_column(Date)
    entry_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    est_commission: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    # Avisos que o dono marca ao ver o anúncio (a API da Shopee não informa estoque).
    out_of_stock: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    price_increased: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="ACTIVE")
    # FICA | SAI | ESCALA | TROCA (troca = sem dado suficiente, NÃO conta como reprovado)
    owner_decision: Mapped[str | None] = mapped_column(Text)
    decision_reason: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class PaidTestDaily(Base):
    __tablename__ = "paid_test_daily"
    __table_args__ = (UniqueConstraint("item_id", "day"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    item_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("paid_test_items.id"), nullable=False
    )
    day: Mapped[date] = mapped_column(Date, nullable=False)
    impressions: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    spend: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, server_default="0")
    clicks: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    sales: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    # Comissão real que o marketplace publicou (NULL = ainda não publicou).
    real_commission: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
