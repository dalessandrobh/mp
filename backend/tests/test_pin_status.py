from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select

from app.domain import pin_status
from app.models.content import Creative
from app.models.social import PinSheetState, SocialPost
from app.models.tracking import AffiliateLink
from app.services import approval_service, pin_service, pin_status_service
from app.services.pin_sheet_service import HEADER

BASE = "https://mp.test"


class FakeSheet:
    def __init__(self, rows):
        self.rows = rows

    def read(self, cells):
        return [HEADER] if cells == "A1:K1" else self.rows


def _row(link, status, url=""):
    return ["2026-12-15", "t", "d", "b", link, "img", 1, 1, 5, status, url]


def _creatives(db):
    cs = db.execute(select(Creative).where(Creative.format == "organic_post")
                    .order_by(Creative.id)).scalars().all()
    links = {}
    for c in cs:
        links[c.id] = db.execute(select(AffiliateLink).where(
            AffiliateLink.creative_id == c.id, AffiliateLink.channel == "pin")).scalar_one()
    return cs, links


def test_resolve_priority():
    r = pin_status.resolve
    assert r(post_status="PUBLISHED", decision=None, sheet="PENDENTE") == pin_status.PUBLICADO
    assert r(post_status=None, decision="APPROVED", sheet=None) == pin_status.APROVADO
    assert r(post_status=None, decision=None, sheet="ERRO") == pin_status.ERRO
    assert r(post_status=None, decision=None, sheet=None) == pin_status.PENDENTE
    assert pin_status.from_sheet(" Publicado ") == pin_status.PUBLICADO
    assert pin_status.sheet_note(pin_status.PUBLICADO, pin_status.PENDENTE)


def test_sheet_row_with_the_final_affiliate_link_matches_the_same_creative(db, ready):
    cs, links = _creatives(db)
    a = cs[0]
    res = pin_status_service.sync_from_sheet(
        db, FakeSheet([_row(links[a.id].short_url, "Publicado", "https://pin.it/x")]),
        now=datetime.now(UTC))
    assert (res.matched, res.published, res.unmatched) == (1, 1, 0)


def test_sheet_publicado_updates_same_record_and_leaves_waiting(db, ready):
    cs, links = _creatives(db)
    a, b, c = cs[:3]
    rows = [
        _row(f"{BASE}/go/{links[a.id].sub_id}", "Publicado", "https://pin.it/x"),
        _row(f"{BASE}/go/{links[b.id].sub_id}", "Aprovado"),
        _row(f"{BASE}/go/{links[c.id].sub_id}", "Erro"),
        _row("https://outro.site/go/naoexiste", "Pendente"),
    ]
    now = datetime.now(UTC)
    before = approval_service.awaiting_count(db, now=now)
    res = pin_status_service.sync_from_sheet(db, FakeSheet(rows), now=now)
    assert (res.matched, res.published, res.approved, res.unmatched) == (3, 1, 1, 1)

    st = pin_status_service.states(db, [a.id, b.id, c.id])
    assert st[a.id].code == "PUBLICADO" and st[a.id].post_url == "https://pin.it/x"
    assert st[b.id].code == "APROVADO"
    assert st[c.id].code == "ERRO"
    # os três saem de "Aguardando"
    assert approval_service.awaiting_count(db, now=now) == before - 3
    # painel (Pins do dia) enxerga o mesmo registro: postado
    cards = {x.creative_id: x for x in pin_service.recent(db, public_base=BASE, now=now)}
    assert cards[a.id].posted is True
    # idempotente: rodar de novo não duplica nada
    again = pin_status_service.sync_from_sheet(db, FakeSheet(rows), now=now)
    assert again.published == 0 and again.approved == 0
    posts = db.execute(select(SocialPost).where(SocialPost.creative_id == a.id)).scalars().all()
    assert len(posts) == 1


def test_mark_posted_in_panel_wins_over_sheet_pending(db, ready):
    cs, links = _creatives(db)
    a = cs[0]
    pin_service.mark_posted(db, a.id)
    pin_status_service.sync_from_sheet(
        db, FakeSheet([_row(f"{BASE}/go/{links[a.id].sub_id}", "Pendente")]))
    (st,) = pin_status_service.states(db, [a.id]).values()
    assert st.code == "PUBLICADO"
    assert st.note == "a planilha ainda diz Pendente"       # avisa, não edita a planilha
    assert db.get(PinSheetState, a.id).sheet_status == "PENDENTE"


def test_wrong_header_reads_nothing(db, ready):
    class Bad(FakeSheet):
        def read(self, cells):
            return [["x"]] if cells == "A1:K1" else self.rows

    res = pin_status_service.sync_from_sheet(db, Bad([]))
    assert res.error and res.rows == 0
    assert Decimal(0) == 0


def _snap(db, product, price, rate, rating="4.9", sales=500):
    from app.models.catalog import ProductSnapshot

    db.add(ProductSnapshot(
        product_id=product.id, price=Decimal(price), commission_rate=Decimal(rate),
        rating=Decimal(rating), sales_volume=sales, stock=None, data_available={},
        captured_at=datetime.now(UTC),
    ))
    db.flush()


def test_queue_applies_commission_floor_and_batch_summary(db, ready):
    a, b, c = ready[:3]
    _snap(db, a, "100", "0.10")          # R$ 10,00 -> passa, prioridade
    _snap(db, b, "100", "0.03")          # R$ 3,00 -> abaixo do piso
    _snap(db, c, "30", "0.30")           # R$ 9,00 mas preço fora de R$ 60–400
    items = {i.product_id: i for i in approval_service.queue(db)}
    assert items[a.id].eligible and items[a.id].priority and items[a.id].commission == "10.00"
    assert not items[b.id].eligible and items[b.id].ineligible_reason == "comissão abaixo do piso"
    assert items[c.id].ineligible_reason == "preço fora de R$ 60–400"
    batch = approval_service.batch_summary(list(items.values()))
    assert batch["eligible_pending"] == 1 and batch["ineligible_pending"] == 2
    assert batch["commission_sum"] == "10.00" and batch["commission_mean"] == "10.00"
    assert batch["warning"] is None


def test_batch_warns_when_nobody_passes(db, ready):
    for p in ready[:3]:
        _snap(db, p, "100", "0.01")
    batch = approval_service.batch_summary(approval_service.queue(db))
    assert batch["eligible_pending"] == 0 and "Não afrouxei" in batch["warning"]
    assert batch["commission_mean"] is None


def test_duplicates_are_flagged_not_blocked():
    def item(cid, pid, title):
        return approval_service.QueueItem(
            creative_id=cid, product_id=pid, title=title, price=None, commission_value=None,
            image_url=None, headline=None, caption=None, created_at=datetime.now(UTC),
            status="PENDING", risk_blocked=False, risk_reason=None)

    notes = approval_service._duplicates([
        item(1, 10, "Bolsa Tote Gocase Mini"), item(2, 10, "Bolsa Tote Gocase Mini"),
        item(3, 11, "bolsa  tote gocase mini"), item(4, 12, "Outro produto"),
    ])
    assert "mesmo produto" in notes[1] and "#2" in notes[1]
    assert "título parecido" in notes[3]
    assert 4 not in notes


def test_unnamed_category_is_sem_categoria_and_health_has_one_autonomy_source(db):
    from fastapi.testclient import TestClient

    from app.api.v1.routes.products import _category
    from app.db.session import get_db
    from app.main import app

    assert _category(["102187"], "shopee", {}) == {
        "id": "102187", "name": "Sem categoria", "named": False}
    assert _category(["102187"], "shopee", {("shopee", "102187"): "Beleza"})["name"] == "Beleza"
    assert _category(["Casa"], "mock", {})["named"] is True

    app.dependency_overrides[get_db] = lambda: db
    try:
        mode = TestClient(app).get("/api/v1/health").json()["mode"]
    finally:
        app.dependency_overrides.pop(get_db, None)
    assert mode["autonomy_required"]["criar_campanha"] == 4
    assert "AI_AUTONOMY_LEVEL" in mode["autonomy_source"]
    assert "autonomy_db_ignored" in mode


def test_board_parameter_is_split_between_suggestion_and_api(db):
    from app.core.config import get_settings
    from app.services import parameters_service

    flat = {p["key"]: p for g in parameters_service.build(db, get_settings())
            for p in g["items"]}
    assert flat["BOARD_SUGGESTION"]["value"].startswith("automático")
    assert flat["PINTEREST_BOARD_ID"]["value"] in ("configurado", "não configurado")
