"""Hub de achadinhos (fase B): cadastro manual, regra de preço, vitrine pública e medição."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.adapters.marketplace.mock.adapter import MockAdapter
from app.core.exceptions import DomainError
from app.db.session import get_db
from app.main import app
from app.models.catalog import ProductSnapshot
from app.models.hub import ACTIVE, EXPIRED, HELD, OUT_OF_STOCK, HubClick, HubOffer, HubPageView
from app.models.tracking import AffiliateLink
from app.services import hub_service as svc
from app.services import kpi_service
from tests.test_content import testing_products  # noqa: F401  (usada via usefixtures)

NOW = datetime(2026, 12, 28, 15, 0, tzinfo=UTC)
PHONE = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
         "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")
ML = "https://meli.la/2AbCdEf"
AMZ = "https://link.amazon/B01Shdjsq"


def _ml(db, **kw):
    args = dict(marketplace="mercadolivre", title="Fritadeira Elétrica 4L", category="Casa",
                price=Decimal("199.90"), affiliate_url=ML, rating=Decimal("4.8"),
                image_url="https://img.test/ml.jpg")
    args.update(kw)
    return svc.register_manual(db, now=NOW, **args)


def _amz(db, **kw):
    args = dict(marketplace="amazon", title="Echo Dot 5ª geração", category="Dispositivos",
                price=Decimal("389"), affiliate_url=AMZ, rating=Decimal("4.7"))
    args.update(kw)
    return svc.register_manual(db, now=NOW, **args)


@pytest.fixture
def client(db):
    app.dependency_overrides[get_db] = lambda: db
    try:
        yield TestClient(app, raise_server_exceptions=False)
    finally:
        app.dependency_overrides.clear()


# ------------------------------------------------------------------ cadastro manual

def test_the_owner_link_is_stored_exactly_as_it_came(db):
    offer = _ml(db, affiliate_url=f"  {ML}  ")
    assert offer.affiliate_url == ML and offer.status == ACTIVE and offer.source == "manual"
    assert offer.est_commission is not None  # percentual de referência da categoria


@pytest.mark.parametrize("marketplace,url", [
    ("mercadolivre", AMZ),                                  # link da outra loja
    ("amazon", ML),
    ("mercadolivre", "https://mp.dsearch.com.br/go/abc"),   # nunca o domínio do MP
    ("mercadolivre", "https://www.mercadolivre.com.br/p/MLB1"),   # link limpo
    ("amazon", "https://www.amazon.com.br/dp/B01Shdjsq"),
    ("mercadolivre", "https://s.shopee.com.br/abc"),
    ("mercadolivre", "http://meli.la/x"),
    ("shopee", "https://s.shopee.com.br/abc"),              # Shopee entra sozinha
])
def test_manual_registration_refuses_anything_but_the_final_marketplace_link(db, marketplace, url):
    with pytest.raises(DomainError):
        svc.register_manual(db, marketplace=marketplace, title="x", category="Casa",
                            price=Decimal("10"), affiliate_url=url)


def test_the_same_link_cannot_be_registered_twice(db):
    _ml(db)
    with pytest.raises(DomainError):
        _ml(db)


# ------------------------------------------------------------------ regra de preço e nota

def _check(db, offer, **kw):
    args = dict(price=None, rating=None, in_stock=True, now=NOW)
    args.update(kw)
    return svc.check_offer(db, offer.id, **args)


def test_lower_price_corrects_and_a_rise_up_to_30_percent_corrects(db):
    offer = _ml(db, price=Decimal("100"))
    assert _check(db, offer, price=Decimal("80")).price == Decimal("80.00")
    assert _check(db, offer, price=Decimal("104")).price == Decimal("104.00")  # +30%
    assert offer.status == ACTIVE


def test_a_rise_above_30_percent_holds_the_offer_until_the_owner_releases_it(db):
    offer = _ml(db, price=Decimal("100"))
    _check(db, offer, price=Decimal("131"))
    assert offer.status == HELD and "31%" in offer.hold_reason
    assert offer.price == Decimal("100.00")        # o preço publicado não muda sozinho
    _check(db, offer, price=Decimal("100"))        # conferir de novo não solta
    assert offer.status == HELD
    svc.release(db, offer.id, price=Decimal("131"), now=NOW)
    assert offer.status == ACTIVE and offer.price == Decimal("131")


def test_a_lower_rating_holds_and_a_higher_rating_corrects(db):
    offer = _ml(db, rating=Decimal("4.8"))
    assert _check(db, offer, rating=Decimal("4.9")).rating == Decimal("4.90")
    _check(db, offer, rating=Decimal("4.5"))
    assert offer.status == HELD and "nota caiu" in offer.hold_reason


def test_out_of_stock_leaves_the_page_and_comes_back_when_available(db):
    offer = _ml(db)
    _check(db, offer, in_stock=False)
    assert offer.status == OUT_OF_STOCK
    assert svc.public_offers(db, now=NOW) == []
    _check(db, offer, in_stock=True)
    assert offer.status == ACTIVE and svc.public_offers(db, now=NOW) == [offer]


def test_a_manual_offer_expires_on_the_date_the_owner_gave(db):
    offer = _ml(db, expires_on=date(2026, 12, 28))
    assert svc.public_offers(db, now=NOW) == [offer]
    later = NOW + timedelta(days=1)
    assert svc.public_offers(db, now=later) == []


# ------------------------------------------------------------------ página pública

def test_the_page_lists_only_active_offers_and_is_noindex(client, db):
    _ml(db)
    held = _amz(db)
    _check(db, held, price=Decimal("900"))
    body = client.get("/achadinhos")
    assert body.status_code == 200
    assert "noindex" in body.headers["x-robots-tag"]
    html = body.text
    assert "Fritadeira Elétrica 4L" in html and "Echo Dot" not in html
    assert "#publi" in html and "Links de afiliado:" in html
    assert 'href="/achadinhos/go/' in html
    assert "meli.la" not in html     # o link final só aparece no redirect (302)


def test_no_marketplace_brand_in_the_page_and_no_price_for_amazon(client, db):
    _ml(db)
    _amz(db)
    html = client.get("/achadinhos").text
    assert "shopee" not in html.lower()
    assert "R$ 199,90" in html                       # preço do ML aparece
    assert "389" not in html                         # o da Amazon, não
    assert "Veja o preço atual na loja" in html
    assert "Associado da Amazon" in html


def test_the_amazon_line_only_shows_when_there_is_an_amazon_offer(client, db):
    _ml(db)
    assert "Associado da Amazon" not in client.get("/achadinhos").text


def test_filters_by_category_and_by_store(client, db):
    _ml(db, category="Casa")
    _ml(db, title="Tênis de Corrida", category="Esporte", affiliate_url="https://meli.la/zzz")
    _amz(db, category="Casa")
    only_sport = client.get("/achadinhos?cat=Esporte").text
    assert "Tênis de Corrida" in only_sport and "Fritadeira" not in only_sport
    only_amazon = client.get("/achadinhos?loja=amazon").text
    assert "Echo Dot" in only_amazon and "Fritadeira" not in only_amazon
    both = client.get("/achadinhos?cat=Casa&loja=mercadolivre").text
    assert "Fritadeira" in both and "Echo Dot" not in both and "Tênis" not in both
    assert "Outras lojas" not in client.get("/achadinhos").text   # sem opção vazia


def test_an_unknown_store_filter_is_ignored_not_an_error(client, db):
    _ml(db)
    assert "Fritadeira" in client.get("/achadinhos?loja=xyz").text


def test_the_page_counts_a_visit_but_a_head_request_does_not(client, db):
    client.head("/achadinhos", headers={"user-agent": PHONE})
    assert db.execute(select(HubPageView)).first() is None
    client.get("/achadinhos", headers={"user-agent": PHONE})
    client.get("/achadinhos", headers={"user-agent": PHONE})
    rows = db.execute(select(HubPageView)).scalars().all()
    assert len(rows) == 2 and [r.is_unique for r in rows] == [True, False]
    assert all(r.visitor_hash and "." not in r.visitor_hash for r in rows)   # sem IP


# ------------------------------------------------------------------ clique de saída

def test_the_click_redirects_to_the_exact_affiliate_link_and_is_counted(client, db):
    offer = _ml(db)
    resp = client.get(f"/achadinhos/go/{offer.id}", headers={"user-agent": PHONE},
                      follow_redirects=False)
    assert resp.status_code == 302 and resp.headers["location"] == ML
    assert "noindex" in resp.headers["x-robots-tag"]
    click = db.execute(select(HubClick)).scalar_one()
    assert click.offer_id == offer.id and click.is_unique and not click.is_bot


def test_a_held_or_unknown_offer_does_not_redirect(client, db):
    offer = _ml(db)
    _check(db, offer, price=Decimal("999"))
    assert client.get(f"/achadinhos/go/{offer.id}", follow_redirects=False).status_code == 404
    assert client.get("/achadinhos/go/99999", follow_redirects=False).status_code == 404


def test_bots_and_repeat_clicks_do_not_count_in_the_stats(client, db):
    offer = _ml(db)
    for ua in (PHONE, PHONE, "facebookexternalhit/1.1"):
        client.get(f"/achadinhos/go/{offer.id}", headers={"user-agent": ua},
                   follow_redirects=False)
    client.get("/achadinhos", headers={"user-agent": PHONE})
    today = datetime.now(svc.TZ)
    stats = svc.stats(db, days=2, now=today)
    last = stats["days"][-1]
    assert last["exit_clicks"] == 1 and last["visitors"] == 1 and last["exit_rate"] == 1.0
    assert stats["top_offers"][0]["exit_clicks"] == 1
    assert stats["days"][0]["exit_rate"] is None   # sem visita é sem dado, não zero


def test_hub_clicks_feed_the_weekly_kpi(client, db):
    offer = _ml(db)
    client.get(f"/achadinhos/go/{offer.id}", headers={"user-agent": PHONE},
               follow_redirects=False)
    week = kpi_service.weekly(db, weeks=1)
    hub = next(c for c in week["weeks"][-1]["channels"] if c["channel"] == "hub")
    assert hub["exit_clicks"] == 1 and hub["mp_clicks"] == 1


# ------------------------------------------------------------------ vitrine Shopee

@pytest.mark.usefixtures("testing_products")
def test_refresh_turns_the_selection_into_hub_offers_with_the_hub_sub_id(db):
    result = svc.refresh(db, MockAdapter(), max_sub_id_length=48, now=NOW)
    assert result.created >= 1 and result.expired == 0
    offers = db.execute(select(HubOffer).where(HubOffer.marketplace == "shopee")).scalars().all()
    assert len(offers) == result.created
    for offer in offers:
        link = db.get(AffiliateLink, offer.affiliate_link_id)
        assert link.channel == "hub" and link.sub_id.endswith("hub")
        assert offer.affiliate_url == link.short_url and "mp." not in offer.affiliate_url
        assert offer.est_commission and offer.status == ACTIVE


@pytest.mark.usefixtures("testing_products")
def test_a_second_refresh_does_not_duplicate_offers_or_links(db):
    svc.refresh(db, MockAdapter(), max_sub_id_length=48, now=NOW)
    first = db.execute(select(HubOffer)).scalars().all()
    links = db.execute(select(AffiliateLink).where(AffiliateLink.channel == "hub")).scalars().all()
    again = svc.refresh(db, MockAdapter(), max_sub_id_length=48, now=NOW)
    assert again.created == 0 and again.updated == len(first)
    assert len(db.execute(select(HubOffer)).scalars().all()) == len(first)
    assert len(db.execute(select(AffiliateLink).where(
        AffiliateLink.channel == "hub")).scalars().all()) == len(links)


@pytest.mark.usefixtures("testing_products")
def test_refresh_applies_the_price_rule_and_drops_what_left_the_selection(db):
    svc.refresh(db, MockAdapter(), max_sub_id_length=48, now=NOW)
    offer = db.execute(select(HubOffer).where(HubOffer.marketplace == "shopee")
                       .order_by(HubOffer.id)).scalars().first()
    snap = db.execute(select(ProductSnapshot).where(
        ProductSnapshot.product_id == offer.product_id)
        .order_by(ProductSnapshot.id.desc())).scalars().first()
    columns = {c.name: getattr(snap, c.name) for c in ProductSnapshot.__table__.columns
               if c.name not in ("id", "captured_at", "price")}
    db.add(ProductSnapshot(price=snap.price * 2, captured_at=datetime.now(UTC),   # subiu 100%
                           **columns))
    db.flush()
    result = svc.refresh(db, MockAdapter(), max_sub_id_length=48, now=NOW)
    db.refresh(offer)
    assert offer.status == HELD and result.held >= 1

    other = db.execute(select(HubOffer).where(
        HubOffer.marketplace == "shopee", HubOffer.id != offer.id)).scalars().first()
    other.product_id = None                           # some da seleção do dia
    other.affiliate_url = "https://s.shopee.com.br/old"
    db.flush()
    after = svc.refresh(db, MockAdapter(), max_sub_id_length=48, now=NOW)
    db.refresh(other)
    assert other.status == EXPIRED and after.expired >= 1
