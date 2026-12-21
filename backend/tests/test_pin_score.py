from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.adapters.marketplace.mock.adapter import MockAdapter
from app.domain import pin_score, pin_theme
from app.models.catalog import ProductSnapshot
from app.services import content_service
from tests.conftest import make_qualify_for_pin
from tests.test_content import testing_products  # noqa: F401

D = Decimal


def test_commission_is_price_times_rate_rounded_to_cents():
    assert pin_score.commission_estimate(D("99.99"), D("0.14")) == D("14.00")
    assert pin_score.commission_estimate(D("15"), D("0.09")) == D("1.35")
    assert pin_score.commission_estimate(None, D("0.1")) is None
    assert pin_score.commission_estimate(D("50"), None) is None


def test_the_floor_is_five_reais_and_four_point_seven_stars():
    ok = dict(price=D("100"), rating=D("4.8"), sales_volume=500)
    assert pin_score.rejection(commission=D("5.00"), **ok) is None
    assert pin_score.rejection(commission=D("4.99"), **ok) == "comissão abaixo do piso"
    assert pin_score.rejection(commission=D("9"), **{**ok, "rating": D("4.69")}) is not None
    assert pin_score.rejection(commission=D("9"), **{**ok, "rating": None}) is not None
    assert pin_score.rejection(commission=None, **ok) is not None


def test_few_sales_are_refused_because_the_rating_count_is_never_available():
    ok = dict(price=D("100"), rating=D("5.0"), commission=D("9"))
    assert pin_score.rejection(sales_volume=100, **ok) is None
    assert pin_score.rejection(sales_volume=99, **ok) == "poucas vendas para confiar na nota"
    assert pin_score.rejection(sales_volume=None, **ok) is not None


def _score(commission, **kw):
    base = dict(rating=D("4.8"), sales_volume=1000, price=D("100"), original_price=None, niche=1)
    base.update(kw)
    return pin_score.score(commission=D(commission), **base)


def test_commission_weighs_more_than_anything_else():
    # R$ 12 com nota e vendas medianas vence R$ 6 com nota e vendas melhores.
    rich = _score("12", rating=D("4.7"), sales_volume=500)
    poor = _score("6", rating=D("4.9"), sales_volume=5000, original_price=D("130"))

    assert rich.score > poor.score
    # E, com o resto igual, mais comissão sempre ganha.
    assert _score("9").score > _score("8").score > _score("6").score


def test_ten_reais_or_more_is_priority():
    assert _score("10").priority and not _score("9.99").priority


def test_real_discount_and_preferred_niche_raise_the_score():
    base = _score("10")
    assert _score("10", original_price=D("200")).score > base.score
    assert _score("10", niche=0).score > base.score > _score("10", niche=2).score


def _set_commission(db, products, rate, rating="4.9"):
    make_qualify_for_pin(db, products)
    for p in products:
        snap = db.execute(
            select(ProductSnapshot).where(ProductSnapshot.product_id == p.id)
            .order_by(ProductSnapshot.id.desc()).limit(1)
        ).scalar_one()
        db.add(ProductSnapshot(
            product_id=p.id, price=snap.price, original_price=snap.original_price,
            commission_rate=D(rate), rating=D(rating), sales_volume=snap.sales_volume,
            data_available=snap.data_available, captured_at=snap.captured_at,
        ))
    db.flush()


@pytest.fixture
def pins(testing_products):  # noqa: F811
    return testing_products


def _choose(db):
    return content_service.choose_for_pin(
        db, MockAdapter(), datetime.now(UTC), min_days_between=30, max_price=None
    )


def test_products_below_the_floor_are_left_out_and_nothing_is_relaxed(db, pins):
    _set_commission(db, pins, "0.00001")

    choices, dropped = _choose(db)
    result = content_service.generate_daily_package(
        db, MockAdapter(), None, count=3, max_sub_id_length=48, llm_cap_usd=D("1"),
        min_days_between=30, max_price=None,
    )

    assert choices == [] and dropped["comissao_ou_nota"] == 3
    assert result.created == 0
    assert any("nenhum produto passou" in w for w in result.warnings)


def test_low_rating_is_left_out(db, pins):
    _set_commission(db, pins, "0.9", rating="4.6")

    assert _choose(db)[0] == []


def test_selected_products_come_with_commission_and_score_best_first(db, pins):
    _set_commission(db, pins, "0.5")

    choices, _ = _choose(db)

    assert len(choices) == 3
    assert all(c.commission >= pin_score.MIN_COMMISSION for c in choices)
    keys = [(not c.priority, not c.in_price_range,
             -float(c.commission) * pin_theme.theme_weight(c.theme)) for c in choices]
    assert keys == sorted(keys)


def test_package_items_carry_commission_and_score(db, pins):
    result = content_service.generate_daily_package(
        db, MockAdapter(), None, count=3, max_sub_id_length=48, llm_cap_usd=D("1"),
        min_days_between=30, max_price=None,
    )

    assert result.created == 3
    assert all(p["commission"] >= 5 and 0 < p["score"] <= 1 for p in result.packages)


def test_a_shop_gets_at_most_two_pins_a_day(db, pins):
    for p in pins:
        p.external_shop_id = "loja-unica"
    db.flush()

    result = content_service.generate_daily_package(
        db, MockAdapter(), None, count=3, max_sub_id_length=48, llm_cap_usd=D("1"),
        min_days_between=30, max_price=None,
    )

    assert result.created == 2 and result.excluded_shop == 1


def test_brands_celimax_and_kappa_are_flagged():
    from app.domain import brand_risk

    assert brand_risk.brands_in("CELIMAX The Vita A Retinal Shot")
    assert brand_risk.brands_in("Camiseta Kappa Masculina")
    assert not brand_risk.brands_in("Bolsa Tote Feminina Minimal")
