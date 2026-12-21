from datetime import UTC, date, datetime
from decimal import Decimal

from app.adapters.marketplace.mock.adapter import MockAdapter
from app.core.config import get_settings
from app.domain import pin_score
from app.models.catalog import Marketplace, Product, ProductSnapshot
from app.models.metrics import ConversionRaw
from app.services import commission_calibration as cal
from app.services import content_service

D = Decimal


def _order(db, oid, amount, paid, item="111", status="PENDING"):
    mp = db.query(Marketplace).first()
    db.add(ConversionRaw(
        marketplace_id=mp.id, source="t", external_order_id=oid, revision=1,
        conversion_date=date(2026, 12, 18), commission_value=D(paid), order_value=D(amount),
        status=status, payload={"orders": [{"items": [
            {"itemId": item, "actualAmount": str(amount), "itemTotalCommission": str(paid)}]}]}))
    db.flush()


def test_no_orders_means_no_calibration(db):
    c = cal.current(db)
    assert c.factor == D("1") and "sem calibração" in c.source


def test_provisional_factor_from_paid_rate_over_catalog_median(db, ready):
    for p in ready:   # catálogo: taxas anunciadas conhecidas
        db.add(ProductSnapshot(product_id=p.id, price=D("100"), commission_rate=D("0.10"),
                               rating=D("4.8"), sales_volume=500, data_available={},
                               captured_at=datetime.now(UTC)))
    db.flush()
    _order(db, "A", "100", "5")
    _order(db, "B", "100", "5")
    _order(db, "C", "100", "5", status="CANCELLED")   # cancelado não conta
    assert cal.current(db).factor == D("1")           # só 2 pedidos válidos: não calibra
    _order(db, "D", "100", "5")
    c = cal.current(db)
    assert c.orders == 3 and c.provisional and c.observed_rate == D("0.05")
    assert c.factor == D("0.500")                     # 5% pago ÷ 10% anunciado


def test_factor_from_matched_orders_and_override(db, ready):
    p = ready[0]
    db.add(ProductSnapshot(product_id=p.id, price=D("100"), commission_rate=D("0.20"),
                           rating=D("4.8"), sales_volume=500, data_available={},
                           captured_at=datetime.now(UTC)))
    db.flush()
    for n in range(5):
        _order(db, f"M{n}", "100", "5", item=p.external_product_id)   # pagou 5% de 20% anunciado
    c = cal.current(db)
    assert not c.provisional and c.factor == D("0.250") and c.matched_orders == 5
    get_settings().commission_calibration_override = D("0.6")
    try:
        assert cal.current(db).factor == D("0.6")
    finally:
        get_settings().commission_calibration_override = None


def test_estimate_and_selection_use_the_factor(db):
    from sqlalchemy import select

    from app.domain.enums import ProductState
    from app.domain.state_machine import transition
    from app.services import discovery_service
    assert pin_score.commission_estimate(D("100"), D("0.20"), D("0.25")) == D("5.00")
    assert pin_score.commission_estimate(D("100"), D("0.20")) == D("20.00")
    discovery_service.run_discovery(db, MockAdapter(), limit=1)
    p = db.execute(select(Product).order_by(Product.id).limit(1)).scalar_one()
    p.image_url = "https://img.test/1.jpg"
    for state in (ProductState.QUALIFICATION, ProductState.CANDIDATE, ProductState.TEST):
        transition(db, product_id=p.id, to_state=state, reason_code="TEST", actor="system")
    db.add(ProductSnapshot(product_id=p.id, price=D("100"), commission_rate=D("0.08"),
                           rating=D("4.8"), sales_volume=900, data_available={},
                           captured_at=datetime.now(UTC)))
    db.flush()
    now = datetime.now(UTC)
    before, _ = content_service.choose_for_pin(db, MockAdapter(), now, min_days_between=0,
                                               max_price=None)
    assert any(c.product.id == p.id and c.commission == D("8.00") for c in before)
    get_settings().commission_calibration_override = D("0.5")   # R$ 8 -> R$ 4: abaixo do piso
    try:
        after, _ = content_service.choose_for_pin(db, MockAdapter(), now, min_days_between=0,
                                                  max_price=None)
    finally:
        get_settings().commission_calibration_override = None
    assert p.id not in [c.product.id for c in after]


def test_cap_is_highest_paid_rate_and_limits_the_estimate(db, ready):
    for n, paid in enumerate(("3", "5", "8")):
        _order(db, f"T{n}", "100", paid)
    c = cal.current(db)
    assert c.cap == D("0.0800")
    assert pin_score.commission_estimate(D("200"), D("0.48"), D("0.549"), c.cap) == D("16.00")
    assert pin_score.commission_estimate(D("200"), D("0.04"), D("0.549"), c.cap) == D("4.39")
    assert c.apply(D("0.48")) == D("0.08")
