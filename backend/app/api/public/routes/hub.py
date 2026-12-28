"""Hub público de achadinhos, em `/achadinhos`.

Reaproveita a vitrine do link na bio (`/l`): mesmo visual, mesmo aviso de afiliado, `noindex`.
Diferenças: mostra ofertas de vários marketplaces, tem filtro por categoria e por loja (sem
JavaScript: são links), tira esgotado da grade e conta visita e clique de saída.

Compliance, em ordem de importância:

* **Sem marca da Shopee.** Os Termos 2.3(a) proíbem nome e logo dela em mídia de afiliado; o
  filtro de loja diz "Mercado Livre", "Amazon" e "Outras lojas" (as demais, sem nomear).
* **Amazon: sem preço na página**, e a frase de Associado só aparece quando há oferta dela.
* **#publi e aviso de afiliado** logo acima da grade.
* O clique passa por `/achadinhos/go/{id}` (302) e vai para o link final de afiliado.
"""

import logging
from html import escape
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.api.public.routes.catalog import (
    DISCLOSURE_LABEL,
    DISCLOSURE_TEXT,
    PALETTE,
    STYLE,
)
from app.api.public.routes.redirect import NO_INDEX, client_ip
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.hub import ACTIVE, HubOffer
from app.services import hub_service

logger = logging.getLogger(__name__)
router = APIRouter(tags=["public"])

GROUP_LABELS = {"mercadolivre": "Mercado Livre", "amazon": "Amazon",
                hub_service.OTHER_STORES: "Outras lojas"}
AMAZON_LINE = "Como Associado da Amazon, eu ganho com compras qualificadas."
EXTRA_STYLE = """
.filters{display:flex;flex-wrap:wrap;gap:8px;justify-content:center;margin:0 auto 14px;
max-width:760px}
.chip{display:inline-block;padding:7px 14px;border-radius:999px;border:1px solid var(--line);
background:var(--card);color:var(--ink);text-decoration:none;font-size:.88rem}
.chip.on{background:var(--strong);color:var(--on-strong);border-color:var(--strong)}
.chip:focus-visible{outline:3px solid var(--orange);outline-offset:2px}
.tag{font-size:.75rem;color:var(--muted)}
.ask{color:var(--muted);font-size:.85rem}
"""


def _href(cat: str | None, group: str | None, src: str | None = None) -> str:
    query = {k: v for k, v in (("cat", cat), ("loja", group), ("src", src)) if v}
    return "/achadinhos" + (f"?{urlencode(query)}" if query else "")


def _chip(label: str, href: str, on: bool) -> str:
    cls = "chip on" if on else "chip"
    current = ' aria-current="true"' if on else ""
    return f'<a class="{cls}" href="{escape(href, quote=True)}"{current}>{escape(label)}</a>'


def _filters(facets: dict, cat: str | None, group: str | None, src: str | None) -> str:
    chips = [_chip("Tudo", _href(None, None, src), not cat and not group)]
    for code in ("mercadolivre", "amazon", hub_service.OTHER_STORES):
        if facets["groups"].get(code):
            chips.append(_chip(GROUP_LABELS[code], _href(cat, code, src), group == code))
    for name, count in facets["categories"]:
        chips.append(_chip(f"{name} ({count})", _href(name, group, src), cat == name))
    return f'<nav class="filters" aria-label="Filtros">{"".join(chips)}</nav>'


def _price(offer: HubOffer) -> str:
    if not hub_service.shows_price(offer.marketplace):
        return '<div class="ask">Veja o preço atual na loja</div>'
    if offer.price is None:
        return ""
    value = f"{offer.price:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f'<div class="price">R$ {value}</div>'


def _meta(offer: HubOffer) -> str:
    if offer.rating is None:
        return ""
    note = f"{offer.rating:.1f}".replace(".", ",")
    return (f'<div class="meta"><span class="rate" aria-label="Nota {note} de 5">'
            f'<span class="star" aria-hidden="true">★</span> '
            f'<span aria-hidden="true">{note}</span></span></div>')


def _card(offer: HubOffer, src: str | None = None) -> str:
    go = f"/achadinhos/go/{offer.id}" + (f"?src={src}" if src else "")
    image = (
        f'<img src="{escape(offer.image_url, quote=True)}" alt="" loading="lazy" '
        f'referrerpolicy="no-referrer">' if offer.image_url else
        '<img alt="" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///'
        'yH5BAEAAAAALAAAAAABAAEAAAIBRAA7">')
    return (
        f'<li><a class="card" href="{go}" '
        f'rel="nofollow noopener sponsored" target="_blank">{image}'
        f'<div class="info"><div class="title">{escape(offer.title)}</div>'
        f'{_meta(offer)}{_price(offer)}<span class="cta">Ver oferta →</span></div></a></li>')


def render(offers: list[HubOffer], facets: dict, *, title: str, subtitle: str,
           cat: str | None, group: str | None, src: str | None = None) -> str:
    body = ("<ul>" + "".join(_card(o, src) for o in offers) + "</ul>" if offers else
            '<p class="empty">Nenhuma oferta com esse filtro agora. Volte mais tarde.</p>')
    amazon = any(o.marketplace == "amazon" for o in offers)
    notes = ("Preços e notas são informados pelas lojas e mudam sem aviso; "
             "confira na página do produto.")
    return (
        '<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="robots" content="noindex, nofollow, noarchive">'
        '<meta name="referrer" content="no-referrer">'
        f'<meta name="theme-color" content="{PALETTE["light"]["orange"]}">'
        f"<title>{escape(title)}</title><style>{STYLE}{EXTRA_STYLE}</style></head>"
        '<body><div class="wrap"><header>'
        f'<h1><span class="pill a">{escape(title)}</span></h1>'
        f'<p class="sub">{escape(subtitle)}</p></header>'
        f'<p class="disclosure"><strong>{escape(DISCLOSURE_LABEL)}</strong> '
        f"{escape(DISCLOSURE_TEXT)} <strong>#publi</strong>"
        f'{" " + escape(AMAZON_LINE) if amazon else ""}</p>'
        f"{_filters(facets, cat, group, src)}{body}"
        f"<footer>{escape(notes)}</footer></div></body></html>"
    )


@router.api_route("/achadinhos", methods=["GET", "HEAD"], include_in_schema=False)
@router.api_route("/achadinhos/", methods=["GET", "HEAD"], include_in_schema=False)
def hub_page(
    request: Request,
    cat: str | None = Query(default=None, max_length=80),
    loja: str | None = Query(default=None, max_length=20),
    src: str | None = Query(default=None, max_length=20),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    group = loja if loja in GROUP_LABELS else None
    src = hub_service.clean_source(src)
    if request.method == "GET":
        try:
            hub_service.record_view(
                db, ip=client_ip(request), user_agent=request.headers.get("user-agent"),
                salt=settings.click_salt, source=src)
        except Exception:
            db.rollback()
            logger.exception("hub_view_record_failed")
    offers = hub_service.public_offers(db, category=cat, group=group)
    html = render(offers, hub_service.facets(db), title=settings.hub_page_title,
                  subtitle=settings.hub_page_subtitle, cat=cat, group=group, src=src)
    return Response(content=html, media_type="text/html; charset=utf-8", headers=NO_INDEX)


@router.get("/achadinhos/go/{offer_id}", include_in_schema=False)
def hub_go(offer_id: int, request: Request,
           src: str | None = Query(default=None, max_length=20),
           db: Session = Depends(get_db),
           settings: Settings = Depends(get_settings)) -> Response:
    offer = db.get(HubOffer, offer_id)
    # Só oferta que está na vitrine: o destino sai do banco, nunca da requisição.
    if offer is None or offer.status != ACTIVE:
        return Response(status_code=404, content="Oferta não encontrada", headers=NO_INDEX)
    try:
        hub_service.record_click(
            db, offer, ip=client_ip(request), user_agent=request.headers.get("user-agent"),
            salt=settings.click_salt, source=src)
    except Exception:
        db.rollback()       # o visitante não paga pelo nosso erro de medição
        logger.exception("hub_click_record_failed", extra={"offer_id": offer_id})
    return RedirectResponse(url=offer.affiliate_url, status_code=302, headers=NO_INDEX)
