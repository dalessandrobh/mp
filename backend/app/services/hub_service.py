"""Hub de achadinhos: ofertas, conferência diária de preço/estoque, cliques e visitas.

Regras que não mudam:

* **Link final de afiliado.** Oferta Shopee leva o link do canal `hub` (sub_id nosso). Oferta de
  Mercado Livre/Amazon leva o link do dono, exatamente como veio; só se aceita `meli.la` e
  `link.amazon`. Nunca o domínio do MP, nunca link limpo.
* **O hub é a fonte da verdade de preço.** Toda conferência (automática na Shopee, manual na ML e
  Amazon) segue a regra da Muse: preço menor ou igual corrige; subiu até 30% corrige; subiu mais,
  ou nota menor, ou esgotado = a oferta sai da vitrine e fica "segurada" até o dono liberar.
* **Amazon não mostra preço na página** (mesma regra dos pins: o preço da Amazon só pode
  aparecer vindo da API dela). O preço fica guardado só para a estimativa de comissão.
* Cliques e visitas guardam só o hash do visitante, nunca o IP.
"""

import logging
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from urllib.parse import urlparse

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import DomainError, NotFound
from app.domain import pin_theme
from app.models.hub import (
    ACTIVE,
    EXPIRED,
    HELD,
    OUT_OF_STOCK,
    REMOVED,
    AbAssignment,
    AbTest,
    HubClick,
    HubOffer,
    HubPageView,
)
from app.models.tracking import AffiliateLink
from app.services import click_service, content_service, paid_test_service, tracking_service
from app.services.click_service import TZ

logger = logging.getLogger(__name__)

MAX_PRICE_RISE_PCT = Decimal(30)
SHOPEE = "shopee"
MANUAL_HOSTS = {"mercadolivre": "meli.la", "amazon": "link.amazon"}
OTHER_STORES = "outras"       # filtro "outras lojas": não nomeia a Shopee (Termos 2.3(a))
HUB_CHANNEL = "hub"
SOURCES = frozenset({"ig", "fb", "pin", "whatsapp"})
DEFAULT_LIMIT = 24
PAGE_LIMIT = 120


def today_br(now: datetime | None = None) -> date:
    return (now or datetime.now(UTC)).astimezone(TZ).date()


def shows_price(marketplace: str) -> bool:
    return marketplace != "amazon"


# ---------- conferência de preço, nota e estoque ----------

def apply_check(offer: HubOffer, *, price: Decimal | None, rating: Decimal | None,
                in_stock: bool, now: datetime) -> str:
    """Aplica a regra de divergência. Devolve o status resultante e atualiza a oferta."""
    offer.checked_at = now
    offer.updated_at = now
    if not in_stock:
        offer.status, offer.hold_reason = OUT_OF_STOCK, "esgotado/indisponível"
        return offer.status
    if offer.status == HELD:
        return offer.status           # segurada só o dono libera
    reasons: list[str] = []
    if price is not None and offer.price is not None and price > offer.price:
        rise = (price - offer.price) / offer.price * 100
        if rise > MAX_PRICE_RISE_PCT:
            reasons.append(f"preço subiu {rise:.0f}% (de {offer.price} para {price}; "
                           f"limite {MAX_PRICE_RISE_PCT}%)")
    if rating is not None and offer.rating is not None and rating < offer.rating:
        reasons.append(f"nota caiu de {offer.rating} para {rating}")
    if reasons:
        offer.status, offer.hold_reason = HELD, "; ".join(reasons)
        return offer.status
    if price is not None:
        offer.price = price
    if rating is not None:
        offer.rating = rating
    if offer.status in (OUT_OF_STOCK, EXPIRED):
        offer.status = ACTIVE
    offer.hold_reason = None
    return offer.status


def check_offer(db: Session, offer_id: int, *, price: Decimal | None, rating: Decimal | None,
                in_stock: bool = True, now: datetime | None = None) -> HubOffer:
    offer = get_offer(db, offer_id)
    if price is not None and price <= 0:
        raise DomainError("preço inválido")
    if rating is not None and not (0 <= rating <= 5):
        raise DomainError("nota inválida (0 a 5)")
    apply_check(offer, price=price, rating=rating, in_stock=in_stock,
                now=now or datetime.now(UTC))
    db.flush()
    return offer


def release(db: Session, offer_id: int, *, price: Decimal | None = None,
            rating: Decimal | None = None, now: datetime | None = None) -> HubOffer:
    """O dono confirma a oferta segurada (com o preço/nota atuais) e ela volta à vitrine."""
    offer = get_offer(db, offer_id)
    if offer.status not in (HELD, OUT_OF_STOCK):
        raise DomainError("só oferta segurada ou esgotada pode ser liberada")
    if price is not None:
        if price <= 0:
            raise DomainError("preço inválido")
        offer.price = price
    if rating is not None:
        offer.rating = rating
    offer.status, offer.hold_reason = ACTIVE, None
    offer.updated_at = now or datetime.now(UTC)
    db.flush()
    return offer


def remove(db: Session, offer_id: int, *, now: datetime | None = None) -> HubOffer:
    offer = get_offer(db, offer_id)
    offer.status, offer.hold_reason = REMOVED, "retirada pelo dono"
    offer.updated_at = now or datetime.now(UTC)
    db.flush()
    return offer


def get_offer(db: Session, offer_id: int) -> HubOffer:
    offer = db.get(HubOffer, offer_id)
    if offer is None:
        raise NotFound(f"oferta {offer_id} não existe")
    return offer


# ---------- cadastro manual (Mercado Livre e Amazon) ----------

def _validate_manual_link(marketplace: str, url: str) -> str:
    from app.services.pin_sheet_service import affiliate_link_error

    url = (url or "").strip()
    error = affiliate_link_error(url)
    if error:
        raise DomainError(error)
    host = (urlparse(url).hostname or "").lower()
    if host != MANUAL_HOSTS[marketplace]:
        raise DomainError(
            f"o link de {paid_test_service.MARKETPLACES[marketplace]} tem de ser "
            f"{MANUAL_HOSTS[marketplace]} (veio {host})")
    return url                        # exatamente como veio


def register_manual(
    db: Session, *, marketplace: str, title: str, category: str | None, price: Decimal,
    affiliate_url: str, original_price: Decimal | None = None, rating: Decimal | None = None,
    image_url: str | None = None, commission_pct: Decimal | None = None,
    expires_on: date | None = None, now: datetime | None = None,
) -> HubOffer:
    marketplace = (marketplace or "").lower()
    if marketplace not in MANUAL_HOSTS:
        raise DomainError("cadastro manual é só mercadolivre ou amazon (Shopee entra sozinha)")
    if not title.strip():
        raise DomainError("informe o título")
    if price is None or price <= 0:
        raise DomainError("informe o preço atual")
    if rating is not None and not (0 <= rating <= 5):
        raise DomainError("nota inválida (0 a 5)")
    if image_url and urlparse(image_url).scheme != "https":
        raise DomainError("a imagem tem de ser um link https")
    url = _validate_manual_link(marketplace, affiliate_url)
    if db.execute(select(HubOffer.id).where(
            HubOffer.marketplace == marketplace, HubOffer.affiliate_url == url)).first():
        raise DomainError("esse link já está cadastrado no hub")
    pct = commission_pct if commission_pct is not None else paid_test_service.reference_pct(
        marketplace, category)
    now = now or datetime.now(UTC)
    offer = HubOffer(
        marketplace=marketplace, source="manual", title=title.strip(),
        category=(category or "").strip() or None, price=price, original_price=original_price,
        rating=rating, image_url=image_url or None, affiliate_url=url,
        est_commission=paid_test_service.estimate(price, pct) if pct else None,
        status=ACTIVE, checked_at=now, expires_on=expires_on)
    db.add(offer)
    db.flush()
    return offer


# ---------- Shopee: seleção do MP vira oferta ----------

@dataclass
class RefreshResult:
    selected: int = 0
    created: int = 0
    updated: int = 0
    expired: int = 0
    held: int = 0
    out_of_stock: int = 0
    manual_expired: int = 0
    warnings: list[str] = field(default_factory=list)


def _hub_link(db: Session, product_id: int) -> AffiliateLink | None:
    return db.execute(
        select(AffiliateLink).where(
            AffiliateLink.product_id == product_id, AffiliateLink.channel == HUB_CHANNEL,
            AffiliateLink.revoked_at.is_(None), AffiliateLink.short_url.isnot(None))
        .order_by(AffiliateLink.id.desc()).limit(1)
    ).scalar_one_or_none()


def _test_products(db: Session, group: str) -> set[int]:
    """Produtos de teste ABERTO num grupo (direto|hub)."""
    return set(db.execute(
        select(AbAssignment.product_id).join(AbTest, AbTest.id == AbAssignment.test_id)
        .where(AbTest.status == "OPEN", AbAssignment.grp == group)).scalars())


def refresh(db: Session, adapter, *, max_sub_id_length: int, max_price: Decimal | None = None,
            limit: int = DEFAULT_LIMIT, now: datetime | None = None) -> RefreshResult:
    """Conferência diária (UC8): a seleção do dia vira a vitrine Shopee; o resto é conferido."""
    now = now or datetime.now(UTC)
    result = RefreshResult()
    choices, _dropped = content_service.choose_for_pin(
        db, adapter, now, min_days_between=0, max_price=max_price)
    # Teste direto × hub: o produto do grupo "hub" tem de estar na vitrine mesmo fora do corte.
    forced = _test_products(db, "hub")
    chosen = choices[:limit] + [c for c in choices[limit:] if c.product.id in forced]
    result.selected = len(chosen)
    if not chosen:
        result.warnings.append("nenhum produto Shopee passou nos critérios do hub")

    seen: set[int] = set()
    for choice in chosen:
        product, snap = choice.product, choice.snapshot
        link = _hub_link(db, product.id)
        if link is None:
            tracking_service.generate_links(
                db, adapter, channel=HUB_CHANNEL, max_sub_id_length=max_sub_id_length,
                only_product_ids={product.id}, states=content_service.ELIGIBLE_STATES)
            link = _hub_link(db, product.id)
        if link is None:
            result.warnings.append(f"produto {product.id}: sem link do hub")
            continue
        category_name = content_service._category_name(db, product, adapter.code)
        category = content_service._board_name(category_name)
        title = content_service._without_brand(
            pin_theme.search_title(product.title, choice.theme, category_name)
        )[:content_service.MAX_PIN_TITLE] or product.title
        offer = db.execute(select(HubOffer).where(
            HubOffer.marketplace == SHOPEE, HubOffer.product_id == product.id)
        ).scalar_one_or_none()
        in_stock = snap.stock is None or snap.stock > 0
        if offer is None:
            offer = HubOffer(
                marketplace=SHOPEE, source="auto", product_id=product.id,
                affiliate_link_id=link.id, title=title, category=category, price=snap.price,
                original_price=snap.original_price, rating=snap.rating,
                image_url=product.image_url, affiliate_url=link.short_url,
                est_commission=choice.commission, status=ACTIVE, checked_at=now)
            db.add(offer)
            result.created += 1
        else:
            result.updated += 1
            offer.title, offer.category, offer.image_url = title, category, product.image_url
            offer.original_price, offer.est_commission = snap.original_price, choice.commission
            offer.affiliate_link_id, offer.affiliate_url = link.id, link.short_url
            if offer.status in (REMOVED, EXPIRED):
                offer.status = ACTIVE        # voltou à seleção do dia
            apply_check(offer, price=snap.price, rating=snap.rating, in_stock=in_stock, now=now)
        if offer.status == HELD:
            result.held += 1
        elif offer.status == OUT_OF_STOCK:
            result.out_of_stock += 1
        db.flush()
        seen.add(offer.id)

    # Quem saiu da seleção do dia sai da vitrine; a oferta manual vence na data que o dono deu.
    for offer in db.execute(select(HubOffer).where(
            HubOffer.source == "auto", HubOffer.status.in_((ACTIVE, OUT_OF_STOCK)))).scalars():
        if offer.id not in seen:
            offer.status, offer.hold_reason = EXPIRED, "saiu da seleção do dia"
            offer.updated_at = now
            result.expired += 1
    today = today_br(now)
    for offer in db.execute(select(HubOffer).where(
            HubOffer.source == "manual", HubOffer.status == ACTIVE,
            HubOffer.expires_on.isnot(None), HubOffer.expires_on < today)).scalars():
        offer.status, offer.hold_reason = EXPIRED, "passou da data de validade"
        offer.updated_at = now
        result.manual_expired += 1
    db.flush()
    return result


# ---------- vitrine pública ----------

def marketplace_group(marketplace: str) -> str:
    return marketplace if marketplace in MANUAL_HOSTS else OTHER_STORES


def public_offers(db: Session, *, category: str | None = None, group: str | None = None,
                  now: datetime | None = None) -> list[HubOffer]:
    today = today_br(now)
    query = select(HubOffer).where(
        HubOffer.status == ACTIVE,
        (HubOffer.expires_on.is_(None)) | (HubOffer.expires_on >= today))
    if category:
        query = query.where(HubOffer.category == category)
    # Teste direto × hub: o produto do grupo "direto" some do hub enquanto o teste está aberto,
    # senão o visitante o acharia pelos dois caminhos e o teste não mediria nada.
    hidden = _test_products(db, "direto")
    if hidden:
        query = query.where(HubOffer.product_id.is_(None) | HubOffer.product_id.notin_(hidden))
    offers = list(db.execute(
        query.order_by(HubOffer.est_commission.desc().nulls_last(), HubOffer.id.desc())
        .limit(PAGE_LIMIT * 2)).scalars())
    if group:
        offers = [o for o in offers if marketplace_group(o.marketplace) == group]
    return offers[:PAGE_LIMIT]


def facets(db: Session, *, now: datetime | None = None) -> dict:
    """Categorias e grupos de loja que existem de fato na vitrine (filtro sem opção vazia)."""
    offers = public_offers(db, now=now)
    cats: dict[str, int] = {}
    groups: dict[str, int] = {}
    for o in offers:
        if o.category:
            cats[o.category] = cats.get(o.category, 0) + 1
        g = marketplace_group(o.marketplace)
        groups[g] = groups.get(g, 0) + 1
    return {"categories": sorted(cats.items()), "groups": groups, "total": len(offers)}


# ---------- medição ----------

def clean_source(value: str | None) -> str | None:
    """`?src=` só vale se for um canal-base conhecido (ig, fb, pin, whatsapp); o resto é ruído."""
    value = (value or "").strip().lower()
    return value if value in SOURCES else None


def record_view(db: Session, *, ip: str | None, user_agent: str | None, salt: str,
                source: str | None = None, now: datetime | None = None) -> None:
    day = (now or datetime.now(TZ)).astimezone(TZ).date()
    fingerprint = click_service.visitor_hash(ip, user_agent, salt=salt, day=day)
    unique = True
    if fingerprint is not None:
        unique = db.execute(select(HubPageView.id).where(
            HubPageView.view_date == day, HubPageView.visitor_hash == fingerprint).limit(1)
        ).first() is None
    db.add(HubPageView(view_date=day, visitor_hash=fingerprint, source=clean_source(source),
                       is_bot=click_service.is_bot(user_agent), is_unique=unique))
    db.flush()


def record_click(db: Session, offer: HubOffer, *, ip: str | None, user_agent: str | None,
                 salt: str, source: str | None = None, now: datetime | None = None) -> None:
    day = (now or datetime.now(TZ)).astimezone(TZ).date()
    fingerprint = click_service.visitor_hash(ip, user_agent, salt=salt, day=day)
    unique = True
    if fingerprint is not None:
        unique = db.execute(select(HubClick.id).where(
            HubClick.offer_id == offer.id, HubClick.click_date == day,
            HubClick.visitor_hash == fingerprint).limit(1)).first() is None
    db.add(HubClick(offer_id=offer.id, click_date=day, visitor_hash=fingerprint,
                    source=clean_source(source),
                    is_bot=click_service.is_bot(user_agent), is_unique=unique))
    db.flush()


def stats(db: Session, *, days: int = 14, now: datetime | None = None) -> dict:
    today = today_br(now)
    first = today - timedelta(days=days - 1)
    views = {d: (v, u) for d, v, u in db.execute(
        select(HubPageView.view_date, func.count(),
               func.count().filter(HubPageView.is_unique.is_(True)))
        .where(HubPageView.view_date >= first, HubPageView.is_bot.is_(False))
        .group_by(HubPageView.view_date)).all()}
    clicks = {d: c for d, c in db.execute(
        select(HubClick.click_date, func.count())
        .where(HubClick.click_date >= first, HubClick.is_bot.is_(False),
               HubClick.is_unique.is_(True)).group_by(HubClick.click_date)).all()}
    series = []
    for i in range(days):
        day = first + timedelta(days=i)
        total, unique = views.get(day, (0, 0))
        out = clicks.get(day, 0)
        series.append({
            "day": day.isoformat(), "views": total, "visitors": unique, "exit_clicks": out,
            # Taxa de saída = quem clicou ÷ quem visitou. Sem visita é sem dado, não zero.
            "exit_rate": round(out / unique, 4) if unique else None,
        })
    top = db.execute(
        select(HubOffer.id, HubOffer.title, HubOffer.marketplace, func.count())
        .join(HubClick, HubClick.offer_id == HubOffer.id)
        .where(HubClick.click_date >= first, HubClick.is_bot.is_(False),
               HubClick.is_unique.is_(True))
        .group_by(HubOffer.id, HubOffer.title, HubOffer.marketplace)
        .order_by(func.count().desc()).limit(10)).all()
    return {
        "days": series,
        "top_offers": [{"offer_id": i, "title": t, "marketplace": m, "exit_clicks": c}
                       for i, t, m, c in top],
    }


def offer_dict(offer: HubOffer) -> dict:
    return {
        "id": offer.id, "marketplace": offer.marketplace, "source": offer.source,
        "title": offer.title, "category": offer.category,
        "price": str(offer.price) if offer.price is not None else None,
        "rating": str(offer.rating) if offer.rating is not None else None,
        "image_url": offer.image_url, "affiliate_url": offer.affiliate_url,
        "est_commission": str(offer.est_commission) if offer.est_commission is not None else None,
        "status": offer.status, "hold_reason": offer.hold_reason,
        "checked_at": offer.checked_at.isoformat() if offer.checked_at else None,
        "expires_on": offer.expires_on.isoformat() if offer.expires_on else None,
    }
