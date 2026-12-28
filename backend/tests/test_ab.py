"""Fase C: teste produto direto × hub no Instagram (pareamento, grupos, aba, medição)."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.adapters.marketplace.mock.adapter import MockAdapter
from app.adapters.sheets.google_sheets import SheetsError
from app.core.exceptions import DomainError
from app.db.session import get_db
from app.domain import ab_pairing as pairing
from app.main import app
from app.models.hub import ACTIVE, HubClick, HubOffer
from app.models.tracking import AffiliateLink, ShopeeReportRow
from app.services import ab_service as svc
from app.services import hub_service
from tests.test_content import testing_products  # noqa: F401  (usada via usefixtures)

NOW = datetime(2026, 12, 29, 15, 0, tzinfo=UTC)
PHONE = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
         "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")


def _c(pid, theme, price):
    return pairing.Candidate(pid, theme, Decimal(price))


# ------------------------------------------------------------------ pareamento (puro)

def test_the_pair_is_the_best_product_and_its_closest_match_in_theme_and_price():
    ranked = [_c(1, "casa", "100"), _c(2, "pet", "105"), _c(3, "casa", "300"),
              _c(4, "casa", "120")]
    first, second, quality = pairing.pick_pair(ranked)
    assert (first.product_id, second.product_id, quality) == (1, 4, "tema e preço")


def test_pair_quality_is_honest_when_there_is_no_good_match():
    assert pairing.pick_pair([_c(1, "casa", "100"), _c(2, "pet", "110")])[2] == "preço"
    assert pairing.pick_pair([_c(1, "casa", "100"), _c(2, "casa", "300")])[2] == "tema"
    assert pairing.pick_pair([_c(1, "casa", "100"), _c(2, "pet", "300")])[2] == "só ranking"
    assert pairing.pick_pair([_c(1, "casa", "100")]) is None


def test_the_draw_is_reproducible_and_complementary():
    a = pairing.draw_groups("1:2026-12-29:1")
    assert a == pairing.draw_groups("1:2026-12-29:1")
    assert set(a) == {"direto", "hub"}
    firsts = {pairing.draw_groups(f"1:2026-12-{d:02d}:1")[0] for d in range(1, 29)}
    assert firsts == {"direto", "hub"}      # nem sempre o mesmo grupo na frente


# ------------------------------------------------------------------ teste e par do dia

def test_only_one_open_test_and_only_instagram(db):
    svc.start_test(db, name="t", now=NOW)
    with pytest.raises(DomainError):
        svc.start_test(db, name="outro", now=NOW)
    with pytest.raises(DomainError):
        svc.start_test(db, name="x", family="tt", now=NOW)


@pytest.mark.usefixtures("testing_products")
def test_the_day_gets_one_direct_and_one_hub_product_and_it_is_idempotent(db):
    test = svc.start_test(db, name="t", now=NOW)
    rows, warnings = svc.assign_day(db, MockAdapter(), test, max_sub_id_length=48, now=NOW)
    assert warnings == [] and len(rows) == 2
    assert {r.grp for r in rows} == {"direto", "hub"}
    direct = next(r for r in rows if r.grp == "direto")
    hub = next(r for r in rows if r.grp == "hub")
    link = db.execute(select(AffiliateLink).where(
        AffiliateLink.product_id == direct.product_id, AffiliateLink.channel == "igdireto")
    ).scalar_one()
    assert link.sub_id.endswith("igdireto") and direct.link == link.short_url
    assert hub.link is None
    again, _ = svc.assign_day(db, MockAdapter(), test, max_sub_id_length=48, now=NOW)
    assert [(r.id, r.grp) for r in again] == [(r.id, r.grp) for r in rows]


@pytest.mark.usefixtures("testing_products")
def test_a_product_is_never_reused_inside_a_test(db):
    test = svc.start_test(db, name="t", now=NOW)
    first, _ = svc.assign_day(db, MockAdapter(), test, max_sub_id_length=48, now=NOW)
    second, notes = svc.assign_day(db, MockAdapter(), test, max_sub_id_length=48,
                                   now=NOW + timedelta(days=1))
    assert second == [] and "dois produtos novos" in notes[0]    # só sobrou 1 dos 3
    assert len({r.product_id for r in first}) == 2


# ------------------------------------------------------------------ hub durante o teste

@pytest.mark.usefixtures("testing_products")
def test_the_direct_product_leaves_the_hub_and_the_hub_product_stays_in(db):
    hub_service.refresh(db, MockAdapter(), max_sub_id_length=48, now=NOW)
    test = svc.start_test(db, name="t", now=NOW)
    rows, _ = svc.assign_day(db, MockAdapter(), test, max_sub_id_length=48, now=NOW)
    direct = next(r for r in rows if r.grp == "direto")
    hub = next(r for r in rows if r.grp == "hub")

    visible = {o.product_id for o in hub_service.public_offers(db, now=NOW)}
    assert direct.product_id not in visible and hub.product_id in visible

    # Mesmo com o corte da vitrine em 1, o do grupo hub continua nela.
    hub_service.refresh(db, MockAdapter(), max_sub_id_length=48, limit=1, now=NOW)
    offer = db.execute(select(HubOffer).where(HubOffer.product_id == hub.product_id)
                       ).scalar_one()
    assert offer.status == ACTIVE

    svc.close_test(db, test.id, now=NOW)       # acabou o teste: o direto volta à vitrine
    hub_service.refresh(db, MockAdapter(), max_sub_id_length=48, now=NOW)
    assert direct.product_id in {o.product_id for o in hub_service.public_offers(db, now=NOW)}


# ------------------------------------------------------------------ aba "Teste IG"

class FakeSheets:
    def __init__(self, header=None, rows=None, fail=None):
        self.header = list(svc.HEADER) if header is None else header
        self.rows, self.appended, self.fail = rows or [], [], fail

    def read(self, cells):
        if self.fail:
            raise SheetsError(self.fail)
        return [self.header] if cells == "A1:E1" else self.rows

    def append(self, rows):
        self.appended.extend(rows)
        return len(rows)


@pytest.fixture
def pair(db, testing_products):  # noqa: F811
    test = svc.start_test(db, name="t", now=NOW)
    rows, _ = svc.assign_day(db, MockAdapter(), test, max_sub_id_length=48, now=NOW)
    return test, rows


def test_the_sheet_gets_one_row_per_group_and_the_direct_row_has_the_link(db, pair):
    _, rows = pair
    sheet = FakeSheets()
    out = svc.deliver(db, sheet, rows, now=NOW)
    assert out.written == 2 and out.error is None
    by_group = {r[2]: r for r in sheet.appended}
    assert by_group["direto"][3].startswith("https://s.shopee.com.br/")
    assert by_group["hub"][3] == svc.NO_LINK_TEXT
    assert all(r[0] == "2026-12-29" and r[1] for r in sheet.appended)
    # Reexecutar não repete a linha.
    again = svc.deliver(db, sheet, rows, now=NOW)
    assert again.written == 0 and len(sheet.appended) == 2


def test_a_wrong_header_or_a_sheet_failure_writes_nothing(db, pair):
    _, rows = pair
    bad = FakeSheets(header=["Data", "Outra coisa"])
    assert "cabeçalho" in svc.deliver(db, bad, rows, now=NOW).error and bad.appended == []
    down = FakeSheets(fail="sem permissão")
    assert svc.deliver(db, down, rows, now=NOW).error == "sem permissão"
    assert all(r.sheet_written_at is None for r in rows)    # tenta de novo depois


def test_an_existing_row_is_not_duplicated(db, pair):
    _, rows = pair
    sheet = FakeSheets(rows=[["2026-12-29", rows[0].title]])
    out = svc.deliver(db, sheet, rows, now=NOW)
    assert out.duplicates == 1 and out.written == 1


# ------------------------------------------------------------------ medição

def test_the_report_counts_direct_clicks_from_the_shopee_report_and_hub_clicks_from_src_ig(
        db, pair):
    test, rows = pair
    direct = next(r for r in rows if r.grp == "direto")
    hub = next(r for r in rows if r.grp == "hub")
    offer = db.execute(select(HubOffer).where(HubOffer.product_id == hub.product_id)
                       ).scalar_one_or_none()
    if offer is None:
        hub_service.refresh(db, MockAdapter(), max_sub_id_length=48, now=NOW)
        offer = db.execute(select(HubOffer).where(HubOffer.product_id == hub.product_id)
                           ).scalar_one()

    assert svc.report(db, test)["groups"]["direto"]["exit_clicks"] is None   # sem relatório
    assert "Sem dado do grupo direto" in svc.report(db, test)["verdict"]

    db.add(ShopeeReportRow(day=test.started_on, sub_id="x1", channel="igdireto",
                           product_id=direct.product_id, clicks=40, orders=1,
                           commission=Decimal("3.00")))
    db.add(ShopeeReportRow(day=test.started_on, sub_id="x2", channel="igdireto",
                           product_id=999999, clicks=500, orders=0, commission=0))  # outro
    for source, bot, unique in (("ig", False, True), ("ig", False, True), ("ig", True, True),
                                ("ig", False, False), ("fb", False, True), (None, False, True)):
        db.add(HubClick(offer_id=offer.id, click_date=test.started_on, source=source,
                        is_bot=bot, is_unique=unique))
    db.flush()

    result = svc.report(db, test)
    assert result["groups"]["direto"]["exit_clicks"] == 40      # só do produto do grupo
    assert result["groups"]["hub"]["exit_clicks"] == 2          # só ig, humano e único
    assert result["groups"]["direto"]["clicks_per_post"] == 40.0
    assert result["groups"]["direto"]["orders"] == 1
    assert "Em andamento" in result["verdict"]                  # 1 dia de 7
    assert len(result["pairs"]) == 2


def test_the_verdict_needs_enough_days_and_clicks_and_never_declares_a_tie_as_a_win(db):
    test = svc.start_test(db, name="t", now=NOW)

    def verdict(direct, hub, days=7):
        groups = {
            "direto": svc._group(7, direct, 0, Decimal(0)),
            "hub": svc._group(7, hub, 0, Decimal(0)),
        }
        return svc._verdict(test, groups, days)

    assert "Em andamento" in verdict(50, 10, days=3)
    assert "Poucos cliques" in verdict(10, 5)
    assert "Sem diferença clara" in verdict(40, 35)
    assert "direto rende 4.0x" in verdict(40, 10)
    assert "hub rende muito mais" in verdict(0, 40)


# ------------------------------------------------------------------ ?src= no hub

@pytest.fixture
def client(db):
    app.dependency_overrides[get_db] = lambda: db
    try:
        yield TestClient(app, raise_server_exceptions=False)
    finally:
        app.dependency_overrides.clear()


def test_src_ig_is_carried_to_the_click_and_unknown_sources_are_dropped(client, db):
    offer = hub_service.register_manual(
        db, marketplace="mercadolivre", title="Fritadeira", category="Casa",
        price=Decimal("199.90"), affiliate_url="https://meli.la/2AbCdEf")
    html = client.get("/achadinhos?src=ig", headers={"user-agent": PHONE}).text
    assert f'href="/achadinhos/go/{offer.id}?src=ig"' in html
    assert "src=ig" in html                        # os filtros também carregam a origem
    resp = client.get(f"/achadinhos/go/{offer.id}?src=ig", headers={"user-agent": PHONE},
                      follow_redirects=False)
    assert resp.status_code == 302 and resp.headers["location"] == "https://meli.la/2AbCdEf"
    assert db.execute(select(HubClick)).scalar_one().source == "ig"

    html2 = client.get("/achadinhos?src=<script>", headers={"user-agent": PHONE}).text
    assert "<script>" not in html2 and "?src=" not in html2
    client.get(f"/achadinhos/go/{offer.id}?src=evil", headers={"user-agent": PHONE},
               follow_redirects=False)
    sources = [c.source for c in db.execute(select(HubClick).order_by(HubClick.id)).scalars()]
    assert sources == ["ig", None]


def test_yesterday_is_not_today_for_the_sheet_date(db):
    assert svc._today(datetime(2026, 12, 29, 1, 0, tzinfo=UTC)) == date(2026, 12, 28)
