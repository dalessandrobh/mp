from datetime import date
from decimal import Decimal

import pytest

from app.core.exceptions import DomainError
from app.domain.paid_test import (
    AGUARDAR,
    ESCALA,
    FICA,
    SAI,
    TROCAR,
    Stats,
    breakeven,
    clicks_growing,
    recommend,
)
from app.services import paid_test_service as svc

D = Decimal


def stats(**kw) -> Stats:
    base = dict(days=1, impressions=0, clicks=0, spend=D("0"), sales=0, commission=D("10"))
    base.update(kw)
    return Stats(**base)


def test_breakeven_is_cpc_over_commission():
    assert breakeven(D("0.50"), D("10")) == D("0.05")
    assert breakeven(None, D("10")) is None


def test_sai_when_out_of_stock_even_with_sale():
    assert recommend(stats(out_of_stock=True, sales=3)).code == SAI
    assert recommend(stats(price_increased=True)).code == SAI


def test_escala_with_two_sales_and_fica_with_one():
    assert recommend(stats(sales=2, impressions=900, clicks=20, spend=D("20"))).code == ESCALA
    assert recommend(stats(sales=1)).code == FICA


def test_trocar_when_ad_did_not_run_is_not_a_rejection():
    r = recommend(stats(days=2, impressions=60))
    assert r.code == TROCAR and "sem marcar como reprovado" in r.reason


def test_sai_zero_clicks_with_500_impressions():
    assert recommend(stats(days=1, impressions=500, clicks=0, spend=D("3"))).code == SAI
    assert recommend(stats(days=1, impressions=499, clicks=0)).code == AGUARDAR


def test_sai_when_cpc_above_commission_tenth_after_30_clicks_or_4_days():
    # comissão R$10 -> teto R$1,00 por clique
    assert recommend(stats(days=2, impressions=900, clicks=30, spend=D("45"))).code == SAI
    assert recommend(stats(days=4, impressions=900, clicks=10, spend=D("12"))).code == SAI
    # ainda cedo: 10 cliques em 2 dias não decide
    assert recommend(stats(days=2, impressions=900, clicks=10, spend=D("12"))).code == AGUARDAR


def test_fica_when_cpc_within_limit_and_clicks_growing():
    r = recommend(stats(days=3, impressions=900, clicks=20, spend=D("10"),
                        daily_clicks=(4, 6, 10)))
    assert r.code == FICA
    flat = recommend(stats(days=3, impressions=900, clicks=20, spend=D("10"),
                           daily_clicks=(10, 6, 4)))
    assert flat.code == AGUARDAR


def test_clicks_growing_needs_two_days():
    assert not clicks_growing((5,))
    assert clicks_growing((1, 1, 3, 3))


def test_round_flow_decide_close_and_never_auto(db, ready):
    p1, p2 = ready[:2]
    rnd = svc.create_round(db, name="R1", started_on=date(2026, 12, 10), target_size=2)
    i1, i2 = svc.add_items(db, rnd.id, [p1.id, p2.id])
    with pytest.raises(DomainError):
        svc.add_items(db, rnd.id, [p1.id])           # já está em teste ativo
    svc.upsert_daily(db, i1.id, day=date(2026, 12, 11), impressions=600, spend=D("2"),
                     clicks=0, sales=0, real_commission=None)
    view = svc.round_view(db, rnd.id, today=date(2026, 12, 12))
    rec = {i["item_id"]: i["recommendation"]["code"] for i in view["items"]}
    assert rec[i1.id] == SAI                          # recomenda, mas...
    assert view["items"][0]["owner_decision"] is None  # ...não decide sozinho
    with pytest.raises(DomainError):
        svc.close_round(db, rnd.id)                   # faltam decisões do dono
    with pytest.raises(DomainError):
        svc.decide(db, i1.id, decision="FICA", reason=" ", actor="human:x")
    svc.decide(db, i1.id, decision="SAI", reason="sem clique", actor="human:x",
               today=date(2026, 12, 12))
    svc.decide(db, i2.id, decision="TROCA", reason="não rodou", actor="human:x",
               today=date(2026, 12, 12))
    svc.close_round(db, rnd.id, today=date(2026, 12, 12))
    # reprovado (SAI) não volta em 30 dias; TROCA não conta como reprovado
    _, rejected = svc._blocked_products(db, date(2026, 12, 20))
    assert p1.id in rejected and p2.id not in rejected
    _, rejected = svc._blocked_products(db, date(2027, 1, 20))
    assert p1.id not in rejected


def test_daily_validations_and_spend_in_financeiro(db, ready):
    from app.services import earnings_service

    p1 = ready[0]
    rnd = svc.create_round(db, name="R", started_on=date(2026, 12, 10))
    (item,) = svc.add_items(db, rnd.id, [p1.id])
    with pytest.raises(DomainError):
        svc.upsert_daily(db, item.id, day=date(2026, 12, 9), impressions=1, spend=D("0"),
                         clicks=0, sales=0, real_commission=None)
    with pytest.raises(DomainError):
        svc.upsert_daily(db, item.id, day=date(2026, 12, 11), impressions=5, spend=D("0"),
                         clicks=9, sales=0, real_commission=None)
    svc.upsert_daily(db, item.id, day=date(2026, 12, 11), impressions=100, spend=D("7.5"),
                     clicks=5, sales=0, real_commission=None)
    svc.upsert_daily(db, item.id, day=date(2026, 12, 11), impressions=120, spend=D("8"),
                     clicks=6, sales=0, real_commission=None)   # corrige o mesmo dia
    days = earnings_service.daily(db, days=10, today=date(2026, 12, 12))
    by_day = {d.date: d for d in days}
    assert by_day[date(2026, 12, 11)].ad_spend == D("8.00")
    assert by_day[date(2026, 12, 10)].ad_spend is None            # sem lançamento = sem dado


def test_candidates_respect_floor_and_exclusions(db, ready):
    from app.adapters.marketplace.mock.adapter import MockAdapter

    adapter = MockAdapter()
    out = svc.candidates(db, adapter, limit=20)
    assert all(c["commission"] >= D("5.00") for c in out["candidates"])
    assert all(c["affiliate_url"] for c in out["candidates"])
    if out["candidates"]:
        top = out["candidates"][0]
        rnd = svc.create_round(db, name="R", started_on=date(2026, 12, 10))
        svc.add_items(db, rnd.id, [top["product_id"]])
        again = svc.candidates(db, adapter, limit=20)
        assert top["product_id"] not in [c["product_id"] for c in again["candidates"]]
        assert again["excluded"]["em_teste_ativo"] == 1
