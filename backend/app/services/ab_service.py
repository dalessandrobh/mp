"""Teste produto direto × hub (UC7), no Instagram: um par por dia, dois grupos, uma aba da planilha.

Como funciona, de ponta a ponta:

1. Todo dia o MP pega os dois melhores candidatos parecidos (tema e preço) da seleção por
   comissão e sorteia o grupo de cada um: **direto** (o post leva o link do produto, canal
   `igdireto`) ou **hub** (o post diz "link na bio", e o produto fica garantido no hub).
2. As duas linhas vão para a aba "Teste IG" da planilha (a Muse lê dali). O MP só anexa.
3. Durante o teste o produto do grupo direto SAI do hub (senão o visitante o acharia pelos
   dois caminhos) e o do grupo hub FICA nele (ver `hub_service`).
4. Medição: direto = cliques do relatório da Shopee no sub_id `igdireto`; hub = cliques de
   saída no hub, vindos de `?src=ig`, só nas ofertas do grupo hub.

O MP não decide quem ganhou: mostra os números e o que ainda falta para concluir. Quem lê e
decide é a Muse, na análise de 3 dias, e o dono.
"""

import logging
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import DomainError, NotFound
from app.domain import ab_pairing, pin_theme
from app.domain import channels as channels_domain
from app.models.catalog import Product
from app.models.hub import AbAssignment, AbTest, HubClick, HubOffer
from app.models.tracking import AffiliateLink, ShopeeReportRow
from app.services import content_service, tracking_service
from app.services.click_service import TZ

logger = logging.getLogger(__name__)

HEADER = ["Data", "Título", "Grupo", "Link do post", "Imagem"]
NO_LINK_TEXT = "Sem link no post: link na bio"
FAMILIES = ("ig",)
MIN_TOTAL_CLICKS = 30
WIN_RATIO = Decimal("1.5")


def _today(now: datetime | None = None) -> date:
    return (now or datetime.now(UTC)).astimezone(TZ).date()


def direct_channel(family: str) -> str:
    return f"{family}{channels_domain.DIRECT}"


# ---------- teste ----------

def active_test(db: Session) -> AbTest | None:
    return db.execute(select(AbTest).where(AbTest.status == "OPEN")
                      .order_by(AbTest.id.desc()).limit(1)).scalar_one_or_none()


def start_test(db: Session, *, name: str, family: str = "ig", min_days: int = 7,
               now: datetime | None = None) -> AbTest:
    if family not in FAMILIES:
        raise DomainError(f"o teste roda só em: {', '.join(FAMILIES)}")
    if active_test(db) is not None:
        raise DomainError("já existe um teste aberto: encerre-o antes de abrir outro")
    if not 3 <= min_days <= 60:
        raise DomainError("duração mínima entre 3 e 60 dias")
    test = AbTest(name=name.strip() or "Direto × hub", family=family, min_days=min_days,
                  started_on=_today(now), status="OPEN")
    db.add(test)
    db.flush()
    return test


def close_test(db: Session, test_id: int, *, now: datetime | None = None) -> AbTest:
    test = get_test(db, test_id)
    test.status, test.closed_on = "CLOSED", _today(now)
    db.flush()
    return test


def get_test(db: Session, test_id: int) -> AbTest:
    test = db.get(AbTest, test_id)
    if test is None:
        raise NotFound(f"teste {test_id} não existe")
    return test


# ---------- atribuição diária ----------

def _day_rows(db: Session, test_id: int, day: date) -> list[AbAssignment]:
    return list(db.execute(select(AbAssignment).where(
        AbAssignment.test_id == test_id, AbAssignment.day == day)
        .order_by(AbAssignment.pair_no, AbAssignment.grp)).scalars())


def assign_day(db: Session, adapter, test: AbTest, *, max_sub_id_length: int,
               max_price: Decimal | None = None,
               now: datetime | None = None) -> tuple[list[AbAssignment], list[str]]:
    """O par do dia. Idempotente: se o dia já tem par, devolve o que existe."""
    now = now or datetime.now(UTC)
    day = _today(now)
    if test.status != "OPEN":
        raise DomainError("o teste está encerrado")
    existing = _day_rows(db, test.id, day)
    if existing:
        return existing, []

    used = set(db.execute(select(AbAssignment.product_id)
                          .where(AbAssignment.test_id == test.id)).scalars())
    choices, _ = content_service.choose_for_pin(
        db, adapter, now, min_days_between=0, max_price=max_price)
    ranked = [c for c in choices if c.product.id not in used]
    by_id = {c.product.id: c for c in ranked}
    pair = ab_pairing.pick_pair([
        ab_pairing.Candidate(c.product.id, c.theme, Decimal(c.snapshot.price)) for c in ranked])
    if pair is None:
        return [], ["não há dois produtos novos para formar o par de hoje"]
    first, second, pair_quality = pair
    groups = ab_pairing.draw_groups(f"{test.id}:{day.isoformat()}:1")

    warnings: list[str] = []
    rows: list[AbAssignment] = []
    for cand, group in ((first, groups[0]), (second, groups[1])):
        choice = by_id[cand.product_id]
        product = choice.product
        category_name = content_service._category_name(db, product, adapter.code)
        title = content_service._without_brand(
            pin_theme.search_title(product.title, choice.theme, category_name)
        )[:content_service.MAX_PIN_TITLE] or product.title
        link_url = None
        if group == ab_pairing.DIRECT:
            link = _direct_link(db, adapter, product.id, test.family, max_sub_id_length)
            if link is None:
                warnings.append(f"produto {product.id}: não consegui o link direto")
                return [], warnings        # par pela metade não vale: tenta de novo amanhã
            link_url = link.short_url
        rows.append(AbAssignment(
            test_id=test.id, day=day, pair_no=1, product_id=product.id, grp=group,
            theme=choice.theme, price=choice.snapshot.price, est_commission=choice.commission,
            title=title, pair_quality=pair_quality, link=link_url))
    db.add_all(rows)
    db.flush()
    return _day_rows(db, test.id, day), warnings


def _direct_link(db: Session, adapter, product_id: int, family: str,
                 max_sub_id_length: int) -> AffiliateLink | None:
    channel = direct_channel(family)

    def lookup() -> AffiliateLink | None:
        return db.execute(select(AffiliateLink).where(
            AffiliateLink.product_id == product_id, AffiliateLink.channel == channel,
            AffiliateLink.revoked_at.is_(None), AffiliateLink.short_url.isnot(None))
            .order_by(AffiliateLink.id.desc()).limit(1)).scalar_one_or_none()

    link = lookup()
    if link is None:
        tracking_service.generate_links(
            db, adapter, channel=channel, max_sub_id_length=max_sub_id_length,
            only_product_ids={product_id}, states=content_service.ELIGIBLE_STATES)
        link = lookup()
    return link


# ---------- planilha "Teste IG" ----------

@dataclass
class SheetOutcome:
    written: int = 0
    duplicates: int = 0
    error: str | None = None
    warnings: list[str] = field(default_factory=list)


def _norm(text) -> str:
    return " ".join(str(text).split()).casefold()


def deliver(db: Session, sheets, rows: list[AbAssignment], *,
            now: datetime | None = None) -> SheetOutcome:
    """Anexa as linhas à aba do teste. Só anexa; cabeçalho diferente = não escreve nada."""
    from app.adapters.sheets.google_sheets import SheetsError

    out = SheetOutcome()
    pending = [r for r in rows if r.sheet_written_at is None]
    if not pending:
        return out
    try:
        header = sheets.read("A1:E1")
        found = header[0] if header else []
        if [_norm(c) for c in found] != [_norm(c) for c in HEADER]:
            raise SheetsError(
                "o cabeçalho da aba do teste não é o esperado, então não escrevi nada. "
                f"Esperado: {HEADER}. Encontrado: {found}")
        existing = {(str(r[0]).strip(), _norm(r[1])) for r in sheets.read("A2:E") if len(r) >= 2}
        by_row: list[tuple[AbAssignment, list]] = []
        for r in pending:
            key = (r.day.isoformat(), _norm(r.title))
            if key in existing:
                out.duplicates += 1
                r.sheet_written_at = now or datetime.now(UTC)   # já está lá: não repetir
                continue
            existing.add(key)
            image = db.get(Product, r.product_id)
            by_row.append((r, [
                r.day.isoformat(), r.title, r.grp,
                r.link if r.grp == ab_pairing.DIRECT else NO_LINK_TEXT,
                (image.image_url if image and image.image_url else "")]))
        if by_row:
            out.written = sheets.append([row for _, row in by_row])
            stamp = now or datetime.now(UTC)
            for r, _ in by_row:
                r.sheet_written_at = stamp
    except (SheetsError, ValueError) as exc:
        out.error = str(exc)
        logger.error("ab_sheet_error: %s", exc)
    db.flush()
    return out


# ---------- leitura do teste ----------

def _group_ids(rows: list[AbAssignment], group: str) -> set[int]:
    return {r.product_id for r in rows if r.grp == group}


def report(db: Session, test: AbTest) -> dict:
    rows = list(db.execute(select(AbAssignment).where(AbAssignment.test_id == test.id)
                           .order_by(AbAssignment.day, AbAssignment.grp)).scalars())
    direct_ids = _group_ids(rows, ab_pairing.DIRECT)
    hub_ids = _group_ids(rows, ab_pairing.HUB)

    # Direto: relatório da Shopee no sub_id igdireto, só dos produtos do grupo.
    report_rows = list(db.execute(select(ShopeeReportRow).where(
        ShopeeReportRow.channel == direct_channel(test.family),
        ShopeeReportRow.day >= test.started_on)).scalars())
    direct_rows = [r for r in report_rows if r.product_id in direct_ids]
    # Hub: clique de saída vindo de ?src=<família>, só nas ofertas do grupo hub.
    hub_clicks = db.execute(
        select(func.count()).select_from(HubClick).join(HubOffer, HubOffer.id == HubClick.offer_id)
        .where(HubOffer.product_id.in_(hub_ids or {0}), HubClick.source == test.family,
               HubClick.click_date >= test.started_on, HubClick.is_bot.is_(False),
               HubClick.is_unique.is_(True))).scalar_one()
    # Pedidos do hub: o relatório da Shopee não separa a origem; entram todas.
    hub_rows = [r for r in db.execute(select(ShopeeReportRow).where(
        ShopeeReportRow.channel == channels_domain.HUB,
        ShopeeReportRow.day >= test.started_on)).scalars() if r.product_id in hub_ids]

    posts = {g: sum(1 for r in rows if r.grp == g) for g in (ab_pairing.DIRECT, ab_pairing.HUB)}
    has_report = bool(direct_rows) or db.execute(
        select(func.count()).select_from(ShopeeReportRow)
        .where(ShopeeReportRow.day >= test.started_on)).scalar_one() > 0
    direct_clicks = sum(r.clicks for r in direct_rows) if has_report else None
    groups = {
        ab_pairing.DIRECT: _group(posts[ab_pairing.DIRECT], direct_clicks,
                                  sum(r.orders for r in direct_rows) if has_report else None,
                                  sum((r.commission for r in direct_rows), Decimal(0))
                                  if has_report else None),
        ab_pairing.HUB: _group(posts[ab_pairing.HUB], hub_clicks,
                               sum(r.orders for r in hub_rows) if has_report else None,
                               sum((r.commission for r in hub_rows), Decimal(0))
                               if has_report else None),
    }
    days = sorted({r.day for r in rows})
    return {
        "test": {"id": test.id, "name": test.name, "family": test.family,
                 "status": test.status, "started_on": test.started_on.isoformat(),
                 "min_days": test.min_days, "days_with_pair": len(days)},
        "groups": groups,
        "verdict": _verdict(test, groups, len(days)),
        "pairs": [
            {"day": r.day.isoformat(), "group": r.grp, "title": r.title, "theme": r.theme,
             "price": str(r.price) if r.price is not None else None,
             "quality": r.pair_quality, "link": r.link,
             "on_sheet": r.sheet_written_at is not None}
            for r in rows],
    }


def _group(posts: int, clicks: int | None, orders: int | None, commission) -> dict:
    return {
        "posts": posts, "exit_clicks": clicks,
        "clicks_per_post": round(clicks / posts, 2) if clicks is not None and posts else None,
        "orders": orders, "commission": str(commission) if commission is not None else None,
    }


def _verdict(test: AbTest, groups: dict, days: int) -> str:
    direct, hub = groups[ab_pairing.DIRECT], groups[ab_pairing.HUB]
    if direct["exit_clicks"] is None:
        return ("Sem dado do grupo direto: importe o relatório da Shopee (os cliques do "
                "direto só vêm de lá).")
    if days < test.min_days:
        return f"Em andamento: {days} de {test.min_days} dias com par. Ainda não dá para concluir."
    total = direct["exit_clicks"] + hub["exit_clicks"]
    if total < MIN_TOTAL_CLICKS:
        return (f"Poucos cliques para concluir ({total}; o mínimo é {MIN_TOTAL_CLICKS}). "
                "Deixe o teste rodar mais.")
    a, b = direct["clicks_per_post"] or 0, hub["clicks_per_post"] or 0
    low, high = min(a, b), max(a, b)
    winner = "direto" if a > b else "hub"
    if high == 0 or (low and Decimal(str(high)) / Decimal(str(low)) < WIN_RATIO):
        return ("Sem diferença clara entre direto e hub (menos de 50% de diferença em cliques "
                "por post). Quem decide é você.")
    ratio = "muito mais" if low == 0 else f"{high / low:.1f}x"
    return (f"O grupo {winner} rende {ratio} cliques por post. É leitura de clique, não de "
            "venda; quem decide é você.")
