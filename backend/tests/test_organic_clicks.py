"""Melhorias de clique orgânico: título de busca, criativo com preço, seleção por comissão,
tema e medição por pin."""

import io
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.marketplace.mock.adapter import MockAdapter
from app.core.exceptions import NotFound
from app.domain import pin_score, pin_theme
from app.domain.enums import ProductState
from app.domain.state_machine import transition
from app.models.catalog import Product, ProductSnapshot
from app.models.social import PinMeasurement
from app.services import content_service, discovery_service, pin_image_service
from app.services import pin_measurement_service as meas

D = Decimal
FONTE = "FONTE DE ÁGUA PARA GATOS Bebedouro Automático 2L Silencioso Frete Grátis Original"


# ---------- tema e título de busca ----------

def test_theme_detection():
    assert pin_theme.theme_of(FONTE) == "pet"
    assert pin_theme.theme_of("Organizador de Cozinha com Gavetas") == "casa"
    assert pin_theme.theme_of("Coisa qualquer") == "outros"
    assert pin_theme.theme_weight("pet") > pin_theme.theme_weight("outros")
    assert pin_theme.theme_weight("casa") > pin_theme.theme_weight("beleza")


def test_search_title_is_short_clean_and_keeps_use():
    title = pin_theme.search_title(FONTE)
    assert len(title) <= 100
    assert "Frete" not in title and "Original" not in title     # ruído do marketplace
    assert title != title.upper() and not title.isupper()        # sem caixa alta
    assert "Gatos" in title and "–" in title                      # produto + benefício
    stacked = "Fone Fone Fone Bluetooth PROMOÇÃO oferta top Fone sem fio"
    out = pin_theme.search_title(stacked)
    assert out.lower().split().count("fone") == 1                # sem palavra empilhada


def test_search_title_never_exceeds_100_even_with_huge_input():
    assert len(pin_theme.search_title("Produto " * 60)) <= 100


def test_benefit_phrases_have_at_most_5_words():
    assert all(len(p.split()) <= pin_theme.BENEFIT_MAX_WORDS for _, _, p in pin_theme.THEMES)


# ---------- criativo com preço ----------

def _photo() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (800, 600), (120, 160, 200)).save(out, format="JPEG")
    return out.getvalue()


def test_price_banner_is_1000x1500_with_band_and_original_stays_available():
    original = pin_image_service.render(_photo())
    banner = pin_image_service.render_with_price(
        _photo(), price=D("159.90"), original_price=D("229.90"),
        benefit="Praticidade pro dia a dia")
    assert Image.open(io.BytesIO(banner)).size == (1000, 1500)
    assert Image.open(io.BytesIO(original)).size == (1000, 1500)
    assert banner != original
    img = Image.open(io.BytesIO(banner))
    assert img.getpixel((5, 1495)) == (198, 40, 40) or img.getpixel((5, 1495))[0] > 150  # faixa
    # sem desconto: faixa escura (segundo e último estilo)
    plain = Image.open(io.BytesIO(pin_image_service.render_with_price(_photo(), price=D("50"))))
    assert plain.getpixel((5, 1495))[0] < 60


def test_discount_only_when_real():
    assert pin_image_service.discount_pct(D("70"), D("100")) == 30
    assert pin_image_service.discount_pct(D("100"), D("100")) is None
    assert pin_image_service.discount_pct(D("100"), None) is None
    assert pin_image_service.discount_pct(D("98"), D("100")) is None     # 2%: não é desconto


def test_brl_formatting():
    assert pin_image_service._brl(D("1234.5")) == "R$ 1.234,50"
    assert pin_image_service._brl(D("38.51")) == "R$ 38,51"


# ---------- seleção por comissão ----------

@pytest.fixture
def catalog(db: Session):
    discovery_service.run_discovery(db, MockAdapter(), limit=4)
    products = db.execute(select(Product).order_by(Product.id).limit(4)).scalars().all()
    for p in products:
        p.image_url = f"https://img.test/{p.id}.jpg"
        for state in (ProductState.QUALIFICATION, ProductState.CANDIDATE, ProductState.TEST):
            transition(db, product_id=p.id, to_state=state, reason_code="TEST", actor="system")
    db.flush()
    return products


def _snap(db, product, *, price, rate, rating="4.8", sales=900, stock=None, original=None):
    db.add(ProductSnapshot(
        product_id=product.id, price=D(price), original_price=D(original) if original else None,
        commission_rate=D(rate), rating=D(rating), sales_volume=sales, stock=stock,
        data_available={}, captured_at=datetime.now(UTC)))
    db.flush()


def _choose(db):
    return content_service.choose_for_pin(
        db, MockAdapter(), datetime.now(UTC), min_days_between=0, max_price=None)


def test_water_fountain_below_floor_and_150_product_enters(db, catalog):
    fonte, caro, medio, pet = catalog
    fonte.title = "Fonte de Água para Gatos 2L"
    caro.title = "Aspirador Robô Inteligente Silencioso"
    medio.title = "Organizador de Cozinha"
    pet.title = "Coleira para Cachorro"
    _snap(db, fonte, price="38.51", rate="0.0509")     # comissão R$ 1,96
    _snap(db, caro, price="159.90", rate="0.10")       # R$ 15,99
    _snap(db, medio, price="80", rate="0.10")          # R$ 8,00
    _snap(db, pet, price="120", rate="0.10")           # R$ 12,00
    choices, dropped = _choose(db)
    ids = [c.product.id for c in choices]
    assert fonte.id not in ids and dropped["comissao_ou_nota"] >= 1
    assert pin_score.commission_estimate(D("38.51"), D("0.0509")) == D("1.96")
    assert ids[0] == caro.id                            # R$ 15,99 vence R$ 12,00 do pet
    assert pet.id in ids and medio.id in ids
    assert choices[0].commission >= pin_score.PRIORITY_COMMISSION
    # R$ 8 não é prioridade (agora é R$ 10), mas continua passando o piso de R$ 5
    medio_choice = next(c for c in choices if c.product.id == medio.id)
    assert not medio_choice.priority


def test_sorted_by_commission_not_discount(db, catalog):
    a, b, *_ = catalog
    _snap(db, a, price="100", rate="0.12", original="400")    # R$ 12, desconto 75%
    _snap(db, b, price="150", rate="0.12", original="160")    # R$ 18, desconto 6%
    choices, _ = _choose(db)
    order = [c.product.id for c in choices if c.product.id in (a.id, b.id)]
    assert order == [b.id, a.id]


def test_out_of_stock_is_not_generated_and_revalidated(db, catalog):
    p = catalog[0]
    _snap(db, p, price="150", rate="0.10", stock=0)
    choices, dropped = _choose(db)
    assert p.id not in [c.product.id for c in choices] and dropped["sem_estoque"] == 1
    # revalidação antes de enfileirar: pacote ok vira fora da fila se o snapshot novo esgotou
    q = catalog[1]
    _snap(db, q, price="150", rate="0.10")
    package = {"product_id": q.id, "price": 150.0, "commission": 15.0}
    kept, warnings = content_service.revalidate_packages(db, [package])
    assert kept and not warnings
    _snap(db, q, price="150", rate="0.10", stock=0)
    kept, warnings = content_service.revalidate_packages(db, [package])
    assert not kept and "esgotado" in warnings[0]
    _snap(db, q, price="20", rate="0.10")               # comissão cai para R$ 2
    kept, warnings = content_service.revalidate_packages(db, [package])
    assert not kept and "comissão" in warnings[0]


def test_preferred_price_range_goes_first(db, catalog):
    a, b, *_ = catalog
    _snap(db, a, price="500", rate="0.10")             # R$ 50, fora de 60–400
    _snap(db, b, price="100", rate="0.10")             # R$ 10, dentro da faixa
    choices, _ = _choose(db)
    order = [c.product.id for c in choices if c.product.id in (a.id, b.id)]
    assert order == [b.id, a.id]


# ---------- geração, medição ----------

def test_generation_records_measurement_title_and_images(db, catalog):
    p = catalog[0]
    p.title = FONTE
    _snap(db, p, price="159.90", rate="0.10", original="229.90")
    result = content_service.generate_daily_package(
        db, MockAdapter(), None, count=1, max_sub_id_length=48, llm_cap_usd=D("1"),
        public_base="https://x.test")
    pkg = next(x for x in result.packages if x["product_id"] == p.id)
    assert len(pkg["title"]) <= 100 and "Frete" not in pkg["title"]
    assert pkg["title_before"] != pkg["title"] and pkg["theme"] == "pet"
    assert pkg["image_price_url"].endswith("/preco.jpg")
    assert pkg["pin_image_url"].endswith(f"/img/{pkg['creative_id']}.jpg")   # banner desligado
    assert "#publi" in pkg["description"]                                    # divulgação fica
    m = db.get(PinMeasurement, pkg["creative_id"])
    assert (m.product_id, m.theme, m.price) == (p.id, "pet", D("159.90"))
    assert m.est_commission == D("15.99") and m.link.endswith(pkg["sub_id"])
    assert m.outbound_clicks is None and m.sales is None     # ainda sem dado


def test_banner_flag_switches_sheet_image(db, catalog):
    p = catalog[0]
    _snap(db, p, price="150", rate="0.10")
    result = content_service.generate_daily_package(
        db, MockAdapter(), None, count=1, max_sub_id_length=48, llm_cap_usd=D("1"),
        public_base="https://x.test", price_banner=True)
    pkg = next(x for x in result.packages if x["product_id"] == p.id)
    assert pkg["pin_image_url"].endswith("/preco.jpg")
    assert pkg["image_original_url"].endswith(".jpg") and "preco" not in pkg["image_original_url"]


def test_import_and_epc_by_theme_and_product(db, catalog):
    a, b, *_ = catalog
    for p, theme in ((a, "pet"), (b, "casa")):
        from app.models.content import Creative
        c = Creative(product_id=p.id, format="pin", headline="h", primary_text="t",
                     call_to_action="x", asset_urls=[], generated_by="template")
        db.add(c)
        db.flush()
        meas.record(db, creative_id=c.id, product_id=p.id, day=date(2026, 12, 20),
                    price=D("100"), est_commission=D("10"), board="B", theme=theme,
                    link="https://x/go/abc")
        if theme == "pet":
            meas.import_numbers(db, c.id, outbound_clicks=40, sales=2, real_commission=D("8"))
    by_theme = {r["label"]: r for r in meas.summary(db, "theme")}
    assert by_theme["pet"]["epc"] == D("0.2000") and by_theme["pet"]["sales"] == 2
    assert by_theme["casa"]["epc"] is None and by_theme["casa"]["outbound_clicks"] is None
    assert {r["label"] for r in meas.summary(db, "product")} == {a.title, b.title}
    with pytest.raises(NotFound):
        meas.import_numbers(db, 999999, outbound_clicks=1, sales=0, real_commission=None)
