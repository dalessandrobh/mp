"""Fixtures dos testes.

Cada teste roda dentro de uma transação que é revertida no fim, então os testes
compartilham o mesmo banco migrado sem sujar um ao outro. Os testes de
append-only precisam do Postgres real — os triggers vivem lá, não no Python.
"""

from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.marketplace.mock.adapter import MockAdapter
from app.db.session import engine
from app.domain.enums import ProductState
from app.domain.state_machine import transition
from app.models.catalog import Marketplace, Product, ProductSnapshot
from app.services import content_service, discovery_service

# Base pública usada nos testes de publicação e de anúncio.
BASE = "https://mp.test"


@pytest.fixture
def db() -> Session:
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def marketplace(db: Session) -> Marketplace:
    record = Marketplace(
        code="mock",
        display_name="Mock Marketplace",
        adapter_class="app.adapters.marketplace.mock.adapter.MockAdapter",
    )
    db.add(record)
    db.flush()
    return record


@pytest.fixture
def product(db: Session, marketplace: Marketplace) -> Product:
    record = Product(
        marketplace_id=marketplace.id,
        external_product_id="p-1",
        title="Produto de teste",
        product_url="https://example.test/p-1",
    )
    db.add(record)
    db.flush()
    return record


def make_qualify_for_pin(db: Session, products) -> None:
    """Os dados do mock não passam do piso do Pin do dia (comissão >= R$ 5 e nota >= 4,7).
    Snapshot é append-only, então grava um novo, mais recente, com taxa e nota que passam, sem
    mexer no preço (outros testes conferem o preço)."""
    for p in products:
        snap = db.execute(
            select(ProductSnapshot).where(ProductSnapshot.product_id == p.id)
            .order_by(ProductSnapshot.captured_at.desc(), ProductSnapshot.id.desc()).limit(1)
        ).scalar_one()
        db.add(ProductSnapshot(
            product_id=p.id, price=snap.price, original_price=snap.original_price,
            commission_rate=max(snap.commission_rate or 0, Decimal("8") / snap.price),
            commission_value=snap.commission_value, rating=max(snap.rating or 0, Decimal("4.8")),
            rating_count=snap.rating_count, sales_volume=max(snap.sales_volume or 0, 500),
            stock=snap.stock,
            data_available=snap.data_available, captured_at=snap.captured_at,
        ))
    db.flush()


@pytest.fixture
def set_autonomy(monkeypatch):
    """set_autonomy(4) liga o nível de autonomia só durante o teste."""
    from app.core.config import get_settings

    def _set(level: int) -> None:
        monkeypatch.setattr(get_settings(), "ai_autonomy_level", level)

    return _set


@pytest.fixture
def ready(db: Session):
    """Três produtos em TEST, com imagem, criativo e legenda do dia."""
    discovery_service.run_discovery(db, MockAdapter(), limit=3)
    products = db.execute(select(Product).order_by(Product.id).limit(3)).scalars().all()
    for p in products:
        p.image_url = f"https://img.test/{p.id}.jpg"
        for state in (ProductState.QUALIFICATION, ProductState.CANDIDATE, ProductState.TEST):
            transition(db, product_id=p.id, to_state=state, reason_code="TEST", actor="system")
    db.flush()
    make_qualify_for_pin(db, products)
    content_service.generate_daily_package(
        db, MockAdapter(), None, count=3, max_sub_id_length=48,
        llm_cap_usd=Decimal("1.00"), public_base=BASE,
    )
    return products
