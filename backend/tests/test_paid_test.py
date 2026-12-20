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
    spend_alert,
)
from app.services import paid_test_service as svc

D = Decimal


def stats(**kw) -> Stats:
    base = dict(days=1, impressions=0, clicks=0, spend=D("0"), sales=0, commission=D("12"))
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
    # comissão R$12 -> teto R$1,20 por clique
    assert recommend(stats(days=2, impressions=900, clicks=30, spend=D("45"))).code == SAI
    assert recommend(stats(days=4, impressions=900, clicks=10, spend=D("15"))).code == SAI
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


URL_ML = "https://meli.la/2AbCdEf"
URL_AMZ = "https://amzn.to/4xYz123"


def reg(db, **kw):
    base = dict(marketplace="mercadolivre", title="Produto ML", category="Beleza",
                reference_price=D("150"), affiliate_url=URL_ML)
    base.update(kw)
    return svc.register_candidate(db, **base)


def test_register_validations_and_link_kept_exactly(db):
    c = reg(db, affiliate_url="  https://meli.la/2AbCdEf?x=1&y=2  ")
    assert c.affiliate_url == "https://meli.la/2AbCdEf?x=1&y=2"     # nada de limpar o link
    assert c.commission_pct == D("16")                              # beleza no ML
    with pytest.raises(DomainError):
        reg(db, marketplace="shopee")                               # Shopee nunca entra
    with pytest.raises(DomainError):
        reg(db, affiliate_url="https://s.shopee.com.br/abc")
    with pytest.raises(DomainError):
        reg(db, affiliate_url="meli.la/sem-esquema")
    with pytest.raises(DomainError):
        reg(db, category="Coisas raras")                            # sem % de referência


def test_reference_percentages():
    assert svc.reference_pct("mercadolivre", "Eletrônicos") == D("5")
    assert svc.reference_pct("mercadolivre", "Casa e decoração") == D("12")
    assert svc.reference_pct("amazon", "Dispositivos Amazon") == D("9.5")
    assert svc.reference_pct("amazon", "Bebê") == D("13")
    assert svc.reference_pct("amazon", "Pet") == D("11")


def test_queue_floor_priority_and_exclusions(db):
    low = reg(db, title="barato", reference_price=D("60"))          # 16% = 9,60 < 12
    mid = reg(db, title="médio", reference_price=D("100"))          # 16,00
    top = reg(db, marketplace="amazon", title="Echo", category="Dispositivos Amazon",
              reference_price=D("389"), affiliate_url=URL_AMZ)      # 36,96
    sold_out = reg(db, title="esgotado", reference_price=D("300"))
    sold_out.out_of_stock = True
    db.flush()
    q = svc.candidates(db, limit=20)
    ids = [c["candidate_id"] for c in q["candidates"]]
    assert ids == [top.id, mid.id]                                  # prioridade (>= 20) primeiro
    assert low.id not in ids and sold_out.id not in ids
    assert q["excluded"]["abaixo_do_piso"] == 1 and q["excluded"]["esgotado"] == 1
    assert q["candidates"][0]["est_commission"] == D("36.96")
    assert q["candidates"][0]["text_rule"] and q["candidates"][1]["text_rule"] is None
    assert all(c["est_commission"] >= D("12") for c in q["candidates"])
    with pytest.raises(DomainError):
        svc.add_items(db, svc.create_round(db, name="R", started_on=date(2026, 12, 10)).id,
                      [low.id])                                     # abaixo do piso não entra


def test_empty_queue_warns_instead_of_lowering_floor(db):
    reg(db, reference_price=D("60"))
    q = svc.candidates(db, limit=20)
    assert q["candidates"] == [] and "Não baixei o critério" in q["warning"]


def test_round_flow_decide_close_and_never_auto(db):
    c1 = reg(db, title="A")
    c2 = reg(db, title="B", marketplace="amazon", category="Bebê", affiliate_url=URL_AMZ)
    rnd = svc.create_round(db, name="R1", started_on=date(2026, 12, 10), target_size=2)
    i1, i2 = svc.add_items(db, rnd.id, [c1.id, c2.id])
    with pytest.raises(DomainError):
        svc.add_items(db, rnd.id, [c1.id])           # já está em teste ativo
    svc.upsert_daily(db, i1.id, day=date(2026, 12, 11), impressions=600, spend=D("2"),
                     clicks=0, sales=0, real_commission=None)
    view = svc.round_view(db, rnd.id, today=date(2026, 12, 12))
    rec = {i["item_id"]: i["recommendation"]["code"] for i in view["items"]}
    assert rec[i1.id] == SAI                          # recomenda, mas...
    assert view["items"][0]["owner_decision"] is None  # ...não decide sozinho
    assert view["items"][0]["marketplace"] == "mercadolivre"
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
    _, rejected = svc._blocked(db, date(2026, 12, 20))
    assert c1.id in rejected and c2.id not in rejected
    _, rejected = svc._blocked(db, date(2027, 1, 20))
    assert c1.id not in rejected


def test_spend_alert_and_floor_break():
    assert spend_alert(D("36"), 0, D("37")) is None
    assert "1x" in spend_alert(D("37"), 0, D("37"))
    assert "2x" in spend_alert(D("75"), 0, D("37"))
    assert spend_alert(D("100"), 1, D("37")) is None            # vendeu: sem alerta
    assert recommend(stats(commission=D("11.99"))).code == SAI   # furou o piso


def test_daily_validations_and_finance_by_marketplace(db):
    from app.services import earnings_service

    c1 = reg(db, title="A")
    c2 = reg(db, title="B", marketplace="amazon", category="Bebê", affiliate_url=URL_AMZ,
             reference_price=D("200"))
    rnd = svc.create_round(db, name="R", started_on=date(2026, 12, 10))
    item, item2 = svc.add_items(db, rnd.id, [c1.id, c2.id])
    with pytest.raises(DomainError):
        svc.upsert_daily(db, item.id, day=date(2026, 12, 9), impressions=1, spend=D("0"),
                         clicks=0, sales=0, real_commission=None)
    with pytest.raises(DomainError):
        svc.upsert_daily(db, item.id, day=date(2026, 12, 11), impressions=5, spend=D("0"),
                         clicks=9, sales=0, real_commission=None)
    svc.upsert_daily(db, item.id, day=date(2026, 12, 11), impressions=100, spend=D("7.5"),
                     clicks=5, sales=0, real_commission=None)
    svc.upsert_daily(db, item.id, day=date(2026, 12, 11), impressions=120, spend=D("8"),
                     clicks=6, sales=1, real_commission=D("16"))   # corrige o mesmo dia
    svc.upsert_daily(db, item2.id, day=date(2026, 12, 11), impressions=50, spend=D("3"),
                     clicks=2, sales=0, real_commission=None)
    fin = {f["date"]: f for f in svc.finance(db, days=5, today=date(2026, 12, 12))}
    ml = fin[date(2026, 12, 11)]["marketplaces"]["mercadolivre"]
    amz = fin[date(2026, 12, 11)]["marketplaces"]["amazon"]
    assert ml["spend"] == D("8.00") and ml["real_commission"] == D("16.00")
    assert amz["spend"] == D("3.00") and amz["real_commission"] is None   # ainda não publicou
    none_day = fin[date(2026, 12, 10)]["marketplaces"]["mercadolivre"]
    assert none_day["spend"] is None and none_day["real_commission"] is None   # sem dado
    # o gasto pago NÃO entra no ROI da Shopee orgânica
    by_day = {d.date: d for d in earnings_service.daily(db, days=5, today=date(2026, 12, 12))}
    assert by_day[date(2026, 12, 11)].ad_spend is None


def test_learning_by_marketplace_and_category(db):
    c1 = reg(db, title="A")
    rnd = svc.create_round(db, name="R", started_on=date(2026, 12, 10))
    (item,) = svc.add_items(db, rnd.id, [c1.id])
    svc.upsert_daily(db, item.id, day=date(2026, 12, 11), impressions=900, spend=D("10"),
                     clicks=70, sales=0, real_commission=None)
    other = reg(db, title="B")            # mesma categoria, sem teste: score desce
    q = svc.candidates(db, limit=20)
    row = next(c for c in q["candidates"] if c["candidate_id"] == other.id)
    assert row["learning_adjust"] == -0.05
    assert svc.history(db)[0]["marketplace"] == "mercadolivre"
