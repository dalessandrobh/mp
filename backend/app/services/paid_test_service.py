"""Esteira de teste paga: fila de candidatos, rodadas, números diários e recomendação.

Nada aqui gasta dinheiro, ativa campanha ou executa decisão: o MP calcula e recomenda, o dono
decide pelo painel (JWT) e a decisão fica gravada com quem decidiu e quando. O link que sai na
fila é o `s.shopee` do canal `pinads` (o /go/ do pin orgânico nunca vai para anúncio, e o link
de anúncio nunca vai para pin orgânico).
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.marketplace.base import MarketplaceAdapter
from app.core.exceptions import DomainError, NotFound
from app.domain import paid_test
from app.domain.paid_test import OWNER_DECISIONS, Stats
from app.models.catalog import Category, Product
from app.models.paid_test import PaidTestDaily, PaidTestItem, PaidTestRound
from app.models.tracking import AffiliateLink
from app.services import content_service
from app.services.content_service import TZ

ADS_CHANNEL = "pinads"
RETURN_AFTER_DAYS = 30           # reprovado só volta à fila depois disso
PRICE_MIN, PRICE_MAX = Decimal("60"), Decimal("400")
LEARN_BONUS, LEARN_PENALTY = 0.05, 0.05   # ajuste do score pela categoria
LEARN_MIN_CLICKS_NO_SALE = 60


def today_br(now: datetime | None = None) -> date:
    return (now or datetime.now(UTC)).astimezone(TZ).date()


# ---------- aprendizado por categoria ----------

@dataclass
class CategoryLearning:
    category: str
    items: int
    clicks: int
    spend: Decimal
    sales: int
    real_commission: Decimal
    roi: Decimal | None
    adjust: float
    note: str


def _category_of(product: Product) -> str | None:
    return str(product.category_path[0]) if product.category_path else None


def category_names(db: Session, marketplace: str) -> dict[str, str]:
    return {
        ext: name for ext, name in db.execute(
            select(Category.external_id, Category.name).where(
                Category.marketplace == marketplace, Category.level == 1)
        ).all()
    }


def learning(db: Session) -> dict[str | None, CategoryLearning]:
    """Histórico por categoria e o ajuste de score: quem vende sobe, quem só clica desce."""
    rows = db.execute(
        select(PaidTestItem, Product, PaidTestDaily)
        .join(Product, Product.id == PaidTestItem.product_id)
        .join(PaidTestDaily, PaidTestDaily.item_id == PaidTestItem.id, isouter=True)
    ).all()
    acc: dict[str | None, dict] = defaultdict(
        lambda: {"items": set(), "clicks": 0, "spend": Decimal(0), "sales": 0,
                 "real": Decimal(0)})
    for item, product, daily in rows:
        a = acc[_category_of(product)]
        a["items"].add(item.id)
        if daily is not None:
            a["clicks"] += daily.clicks
            a["spend"] += daily.spend
            a["sales"] += daily.sales
            a["real"] += daily.real_commission or Decimal(0)
    out: dict[str | None, CategoryLearning] = {}
    for cat, a in acc.items():
        roi = ((a["real"] - a["spend"]) / a["spend"]).quantize(Decimal("0.0001")) \
            if a["spend"] > 0 else None
        adjust, note = 0.0, "sem histórico suficiente"
        if a["sales"] >= 1:
            adjust, note = LEARN_BONUS, f"categoria já vendeu {a['sales']} no teste: sobe"
        elif a["clicks"] >= LEARN_MIN_CLICKS_NO_SALE:
            adjust, note = -LEARN_PENALTY, f"{a['clicks']} cliques e nenhuma venda: desce"
        out[cat] = CategoryLearning(
            cat or "", len(a["items"]), a["clicks"], a["spend"], a["sales"], a["real"], roi,
            adjust, note)
    return out


# ---------- fila de candidatos ----------

def _ads_links(db: Session, product_ids: list[int]) -> dict[int, str]:
    if not product_ids:
        return {}
    links = db.execute(
        select(AffiliateLink).where(
            AffiliateLink.product_id.in_(product_ids), AffiliateLink.channel == ADS_CHANNEL,
            AffiliateLink.revoked_at.is_(None), AffiliateLink.short_url.is_not(None),
        ).order_by(AffiliateLink.id)
    ).scalars()
    return {link.product_id: link.short_url for link in links}   # o último vence


def _blocked_products(db: Session, today: date) -> tuple[set[int], set[int]]:
    """(em teste ativo, reprovado há menos de 30 dias)."""
    active = set(db.execute(
        select(PaidTestItem.product_id).where(PaidTestItem.status == "ACTIVE")).scalars())
    cutoff = today - timedelta(days=RETURN_AFTER_DAYS)
    rejected = set(db.execute(
        select(PaidTestItem.product_id).where(
            PaidTestItem.owner_decision == "SAI", PaidTestItem.ended_on > cutoff)).scalars())
    return active, rejected


def candidates(
    db: Session, adapter: MarketplaceAdapter, *, limit: int = 20, now: datetime | None = None,
) -> dict:
    now = now or datetime.now(UTC)
    today = today_br(now)
    choices, dropped = content_service.choose_for_pin(
        db, adapter, now, min_days_between=0, max_price=None)
    active, rejected = _blocked_products(db, today)
    links = _ads_links(db, [c.product.id for c in choices])
    names = category_names(db, adapter.code)
    learned = learning(db)
    excluded = {"em_teste_ativo": 0, "reprovado_recente": 0, "sem_link_de_afiliado": 0}
    rows: list[dict] = []
    for c in choices:
        pid = c.product.id
        if pid in active:
            excluded["em_teste_ativo"] += 1
            continue
        if pid in rejected:
            excluded["reprovado_recente"] += 1
            continue
        url = links.get(pid)
        if not url:
            excluded["sem_link_de_afiliado"] += 1
            continue
        cat = _category_of(c.product)
        learn = learned.get(cat)
        adjust = learn.adjust if learn else 0.0
        snap = c.snapshot
        discount = None
        if snap.original_price and snap.original_price > snap.price:
            discount = float(((snap.original_price - snap.price) / snap.original_price) * 100)
        rows.append({
            "product_id": pid, "title": c.product.title, "price": snap.price,
            "rating": snap.rating, "sales_volume": snap.sales_volume,
            "commission_pct": (snap.commission_rate * 100).quantize(Decimal("0.01"))
            if snap.commission_rate is not None else None,
            "commission": c.commission, "priority": c.priority,
            "in_price_range": PRICE_MIN <= snap.price <= PRICE_MAX,
            "discount_pct": round(discount, 1) if discount is not None else None,
            "base_score": c.score, "learning_adjust": adjust,
            "score": round(c.score + adjust, 4),
            "learning_note": learn.note if learn else None,
            "category": names.get(cat or "") or ("Sem categoria"),
            "stock": "não informado pela Shopee",
            "affiliate_url": url, "image_url": c.product.image_url,
        })
    rows.sort(key=lambda r: (not r["priority"], not r["in_price_range"], -r["score"],
                             r["product_id"]))
    return {"candidates": rows[:limit], "total": len(rows),
            "below_floor_or_filtered": dropped, "excluded": excluded}


# ---------- rodadas ----------

def create_round(db: Session, *, name: str, started_on: date, target_size: int = 10,
                 notes: str | None = None) -> PaidTestRound:
    rnd = PaidTestRound(name=name, started_on=started_on, target_size=target_size, notes=notes)
    db.add(rnd)
    db.flush()
    return rnd


def _get_round(db: Session, round_id: int) -> PaidTestRound:
    rnd = db.get(PaidTestRound, round_id)
    if rnd is None:
        raise NotFound(f"rodada {round_id} não existe")
    return rnd


def _get_item(db: Session, item_id: int) -> PaidTestItem:
    item = db.get(PaidTestItem, item_id)
    if item is None:
        raise NotFound(f"item {item_id} não existe")
    return item


def add_items(db: Session, round_id: int, product_ids: list[int], *,
              started_on: date | None = None) -> list[PaidTestItem]:
    rnd = _get_round(db, round_id)
    if rnd.status != "OPEN":
        raise DomainError("rodada fechada: abra outra para testar mais produtos")
    active, _ = _blocked_products(db, today_br())
    snaps = content_service._latest_snapshots(db, product_ids)
    added: list[PaidTestItem] = []
    for pid in product_ids:
        if db.get(Product, pid) is None:
            raise NotFound(f"produto {pid} não existe")
        if pid in active:
            raise DomainError(f"produto {pid} já está em teste ativo")
        snap = snaps.get(pid)
        price = snap.price if snap else None
        est = None
        if snap and snap.price is not None and snap.commission_rate is not None:
            est = (snap.price * snap.commission_rate).quantize(Decimal("0.01"))
        item = PaidTestItem(round_id=rnd.id, product_id=pid,
                            started_on=started_on or rnd.started_on,
                            entry_price=price, est_commission=est)
        db.add(item)
        added.append(item)
    db.flush()
    return added


def upsert_daily(db: Session, item_id: int, *, day: date, impressions: int, spend: Decimal,
                 clicks: int, sales: int, real_commission: Decimal | None) -> PaidTestDaily:
    item = _get_item(db, item_id)
    if min(impressions, clicks, sales) < 0 or spend < 0:
        raise DomainError("números não podem ser negativos")
    if clicks > impressions:
        raise DomainError("cliques não podem passar de impressões")
    if day < item.started_on:
        raise DomainError("o dia é anterior ao início do teste deste produto")
    row = db.execute(select(PaidTestDaily).where(
        PaidTestDaily.item_id == item_id, PaidTestDaily.day == day)).scalar_one_or_none()
    if row is None:
        row = PaidTestDaily(item_id=item_id, day=day)
        db.add(row)
    row.impressions, row.spend, row.clicks, row.sales = impressions, spend, clicks, sales
    row.real_commission = real_commission
    row.updated_at = datetime.now(UTC)
    db.flush()
    return row


def set_flags(db: Session, item_id: int, *, out_of_stock: bool | None,
              price_increased: bool | None) -> PaidTestItem:
    item = _get_item(db, item_id)
    if out_of_stock is not None:
        item.out_of_stock = out_of_stock
    if price_increased is not None:
        item.price_increased = price_increased
    db.flush()
    return item


def item_view(db: Session, item: PaidTestItem, today: date) -> dict:
    product = db.get(Product, item.product_id)
    days = list(db.execute(select(PaidTestDaily).where(PaidTestDaily.item_id == item.id)
                           .order_by(PaidTestDaily.day)).scalars())
    impressions = sum(d.impressions for d in days)
    clicks = sum(d.clicks for d in days)
    spend = sum((d.spend for d in days), Decimal(0))
    sales = sum(d.sales for d in days)
    real = sum((d.real_commission for d in days if d.real_commission is not None), Decimal(0))
    has_real = any(d.real_commission is not None for d in days)
    end = item.ended_on or today
    stats = Stats(
        days=max((end - item.started_on).days + 1, 1), impressions=impressions, clicks=clicks,
        spend=spend, sales=sales, commission=item.est_commission,
        daily_clicks=tuple(d.clicks for d in days), out_of_stock=item.out_of_stock,
        price_increased=item.price_increased)
    rec = paid_test.recommend(stats)
    roi = ((real - spend) / spend).quantize(Decimal("0.0001")) if has_real and spend > 0 else None
    return {
        "item_id": item.id, "product_id": item.product_id,
        "title": product.title if product else None, "status": item.status,
        "started_on": item.started_on, "ended_on": item.ended_on,
        "est_commission": item.est_commission, "days": stats.days,
        "impressions": impressions, "spend": spend, "clicks": clicks, "sales": sales,
        "cpc": rec.cpc, "breakeven_cvr": rec.breakeven_cvr,
        "real_commission": real if has_real else None, "roi": roi,
        "out_of_stock": item.out_of_stock, "price_increased": item.price_increased,
        "recommendation": {"code": rec.code, "label": rec.label, "reason": rec.reason},
        "owner_decision": item.owner_decision, "decision_reason": item.decision_reason,
        "daily": [{"day": d.day, "impressions": d.impressions, "spend": d.spend,
                   "clicks": d.clicks, "sales": d.sales, "real_commission": d.real_commission}
                  for d in days],
    }


def round_view(db: Session, round_id: int, today: date | None = None) -> dict:
    rnd = _get_round(db, round_id)
    today = today or today_br()
    items = db.execute(select(PaidTestItem).where(PaidTestItem.round_id == rnd.id)
                       .order_by(PaidTestItem.id)).scalars()
    return {"id": rnd.id, "name": rnd.name, "started_on": rnd.started_on,
            "ended_on": rnd.ended_on, "status": rnd.status, "target_size": rnd.target_size,
            "items": [item_view(db, i, today) for i in items]}


def list_rounds(db: Session) -> list[dict]:
    rounds = db.execute(select(PaidTestRound).order_by(PaidTestRound.id.desc())).scalars()
    return [{"id": r.id, "name": r.name, "started_on": r.started_on, "ended_on": r.ended_on,
             "status": r.status, "target_size": r.target_size} for r in rounds]


def decide(db: Session, item_id: int, *, decision: str, reason: str, actor: str,
           today: date | None = None) -> PaidTestItem:
    """Decisão DO DONO. SAI e TROCA encerram o produto; FICA e ESCALA mantêm."""
    if decision not in OWNER_DECISIONS:
        raise DomainError(f"decisão inválida: {decision} (use {', '.join(OWNER_DECISIONS)})")
    if not reason.strip():
        raise DomainError("informe o motivo da decisão")
    item = _get_item(db, item_id)
    item.owner_decision = decision
    item.decision_reason = reason.strip()
    item.decided_by = actor
    item.decided_at = datetime.now(UTC)
    if decision in ("SAI", "TROCA"):
        item.status = "ENDED"
        item.ended_on = today or today_br()
    else:
        item.status = "ACTIVE"
        item.ended_on = None
    db.flush()
    return item


def replacement(db: Session, adapter: MarketplaceAdapter, round_id: int,
                now: datetime | None = None) -> dict:
    """Próximos da fila para completar a rodada. Quem saiu não volta (a fila já o exclui)."""
    rnd = _get_round(db, round_id)
    active_in_round = db.execute(select(PaidTestItem).where(
        PaidTestItem.round_id == rnd.id, PaidTestItem.status == "ACTIVE")).scalars().all()
    need = max(rnd.target_size - len(active_in_round), 0)
    queue = candidates(db, adapter, limit=need, now=now) if need else {"candidates": []}
    return {"round_id": rnd.id, "needed": need, "proposed": queue["candidates"]}


def close_round(db: Session, round_id: int, *, today: date | None = None) -> PaidTestRound:
    rnd = _get_round(db, round_id)
    pending = db.execute(select(PaidTestItem).where(
        PaidTestItem.round_id == rnd.id, PaidTestItem.owner_decision.is_(None))).scalars().all()
    if pending:
        ids = ", ".join(str(i.id) for i in pending)
        raise DomainError(f"faltam decisões do dono nos itens: {ids}")
    rnd.status = "CLOSED"
    rnd.ended_on = today or today_br()
    for item in db.execute(select(PaidTestItem).where(
            PaidTestItem.round_id == rnd.id, PaidTestItem.status == "ACTIVE")).scalars():
        item.status = "ENDED"
        item.ended_on = rnd.ended_on
    db.flush()
    return rnd


def history(db: Session) -> list[dict]:
    names_cache: dict[str, str] = {}
    out = []
    for cat, learn in learning(db).items():
        if cat and cat not in names_cache:
            names_cache[cat] = category_names(db, "shopee").get(cat) or "Sem categoria"
        out.append({
            "category": names_cache.get(cat or "", "Sem categoria"), "items": learn.items,
            "clicks": learn.clicks, "spend": learn.spend, "sales": learn.sales,
            "real_commission": learn.real_commission, "roi": learn.roi,
            "score_adjust": learn.adjust, "note": learn.note})
    out.sort(key=lambda r: (-r["sales"], -r["clicks"]))
    return out
