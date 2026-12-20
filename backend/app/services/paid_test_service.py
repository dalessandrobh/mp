"""Esteira de teste paga: só Mercado Livre e Amazon. Shopee é orgânico e não entra aqui.

Nada aqui gasta dinheiro, ativa campanha ou executa decisão: o MP calcula e recomenda, o dono
decide pelo painel (JWT) e a decisão fica gravada com quem decidiu e quando. Os links de afiliado
(meli.la / link.amazon) são gerados pelo dono fora do MP e cadastrados à mão: o MP guarda o link
exatamente como veio e nunca o gera, encurta ou limpa. O destino do anúncio é esse link.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from urllib.parse import urlparse

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import DomainError, NotFound
from app.domain import paid_test
from app.domain.paid_test import OWNER_DECISIONS, PAID_FLOOR, PAID_PRIORITY, Stats
from app.models.paid_test import PaidCandidate, PaidTestDaily, PaidTestItem, PaidTestRound
from app.services.content_service import TZ

MARKETPLACES = {"mercadolivre": "Mercado Livre", "amazon": "Amazon"}
RETURN_AFTER_DAYS = 30           # reprovado só volta à fila depois disso
LEARN_BONUS, LEARN_PENALTY = 0.05, 0.05   # ajuste do score pela categoria
LEARN_MIN_CLICKS_NO_SALE = 60
AMAZON_TEXT_RULE = "Amazon: nunca coloque o preço no texto do pin ou do anúncio."

# Percentuais de REFERÊNCIA para selecionar produto (palavra na categoria -> %). A comissão
# exibida é sempre uma estimativa; o dono pode informar o percentual exato no cadastro.
COMMISSION_REFERENCE: dict[str, list[tuple[tuple[str, ...], Decimal]]] = {
    "mercadolivre": [
        (("eletr", "celular", "informatica", "informática", "camera", "câmera"), Decimal("5")),
        (("beleza", "moda", "esporte", "roupa", "calcado", "calçado"), Decimal("16")),
        (("casa", "bebe", "bebê", "ferramenta", "cozinha", "decor"), Decimal("12")),
    ],
    "amazon": [
        (("dispositivo", "echo", "kindle", "fire tv", "alexa"), Decimal("9.5")),
        (("bebe", "bebê", "beleza"), Decimal("13")),
        (("pet", "roupa", "moda", "vestuario", "vestuário"), Decimal("11")),
        (("casa", "eletr", "cozinha"), Decimal("8")),
    ],
}


def today_br(now: datetime | None = None) -> date:
    return (now or datetime.now(UTC)).astimezone(TZ).date()


def reference_pct(marketplace: str, category: str | None) -> Decimal | None:
    text = (category or "").lower()
    for words, pct in COMMISSION_REFERENCE.get(marketplace, []):
        if any(w in text for w in words):
            return pct
    return None


def estimate(price: Decimal, pct: Decimal) -> Decimal:
    return (Decimal(price) * Decimal(pct) / 100).quantize(Decimal("0.01"))


def _validate_url(url: str) -> str:
    url = (url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise DomainError("o link de afiliado precisa ser uma URL completa (https://...)")
    if "shopee" in parsed.netloc.lower():
        raise DomainError("link da Shopee não entra no teste pago (Shopee é só orgânico)")
    return url   # guardado exatamente como veio


# ---------- candidatos (cadastro manual) ----------

def register_candidate(
    db: Session, *, marketplace: str, title: str, category: str | None,
    reference_price: Decimal, affiliate_url: str, commission_pct: Decimal | None = None,
    image_url: str | None = None, original_price: Decimal | None = None,
    rating: Decimal | None = None, rating_count: int | None = None,
) -> PaidCandidate:
    marketplace = (marketplace or "").lower()
    if marketplace not in MARKETPLACES:
        raise DomainError("marketplace inválido: o teste pago é só mercadolivre ou amazon "
                          "(Shopee fica no orgânico)")
    if not title.strip():
        raise DomainError("informe o título")
    if reference_price is None or reference_price <= 0:
        raise DomainError("informe o preço de referência")
    pct = commission_pct if commission_pct is not None else reference_pct(marketplace, category)
    if pct is None or pct <= 0:
        raise DomainError("não achei o percentual de comissão da categoria: informe "
                          "commission_pct")
    cand = PaidCandidate(
        marketplace=marketplace, title=title.strip(), category=(category or "").strip() or None,
        reference_price=reference_price, original_price=original_price, commission_pct=pct,
        affiliate_url=_validate_url(affiliate_url), image_url=image_url, rating=rating,
        rating_count=rating_count)
    db.add(cand)
    db.flush()
    return cand


def _cand_commission(c: PaidCandidate) -> Decimal:
    return estimate(c.reference_price, c.commission_pct)


# ---------- aprendizado por categoria e marketplace ----------

@dataclass
class CategoryLearning:
    marketplace: str
    category: str
    items: int
    clicks: int
    spend: Decimal
    sales: int
    real_commission: Decimal
    roi: Decimal | None
    adjust: float
    note: str


def _key(c: PaidCandidate) -> tuple[str, str]:
    return c.marketplace, (c.category or "Sem categoria")


def learning(db: Session) -> dict[tuple[str, str], CategoryLearning]:
    """Histórico por marketplace+categoria e o ajuste de score: quem vende sobe, quem só clica
    desce."""
    rows = db.execute(
        select(PaidTestItem, PaidCandidate, PaidTestDaily)
        .join(PaidCandidate, PaidCandidate.id == PaidTestItem.candidate_id)
        .join(PaidTestDaily, PaidTestDaily.item_id == PaidTestItem.id, isouter=True)
    ).all()
    acc: dict[tuple[str, str], dict] = defaultdict(
        lambda: {"items": set(), "clicks": 0, "spend": Decimal(0), "sales": 0,
                 "real": Decimal(0)})
    for item, cand, daily in rows:
        a = acc[_key(cand)]
        a["items"].add(item.id)
        if daily is not None:
            a["clicks"] += daily.clicks
            a["spend"] += daily.spend
            a["sales"] += daily.sales
            a["real"] += daily.real_commission or Decimal(0)
    out: dict[tuple[str, str], CategoryLearning] = {}
    for key, a in acc.items():
        roi = ((a["real"] - a["spend"]) / a["spend"]).quantize(Decimal("0.0001")) \
            if a["spend"] > 0 else None
        adjust, note = 0.0, "sem histórico suficiente"
        if a["sales"] >= 1:
            adjust, note = LEARN_BONUS, f"categoria já vendeu {a['sales']} no teste: sobe"
        elif a["clicks"] >= LEARN_MIN_CLICKS_NO_SALE:
            adjust, note = -LEARN_PENALTY, f"{a['clicks']} cliques e nenhuma venda: desce"
        out[key] = CategoryLearning(
            key[0], key[1], len(a["items"]), a["clicks"], a["spend"], a["sales"], a["real"], roi,
            adjust, note)
    return out


# ---------- fila de candidatos ----------

def _blocked(db: Session, today: date) -> tuple[set[int], set[int]]:
    """(em teste ativo, reprovado há menos de 30 dias)."""
    active = set(db.execute(
        select(PaidTestItem.candidate_id).where(PaidTestItem.status == "ACTIVE")).scalars())
    cutoff = today - timedelta(days=RETURN_AFTER_DAYS)
    rejected = set(db.execute(
        select(PaidTestItem.candidate_id).where(
            PaidTestItem.owner_decision == "SAI", PaidTestItem.ended_on > cutoff)).scalars())
    return active, rejected


def _score(c: PaidCandidate, commission: Decimal, adjust: float) -> float:
    """Comissão em R$ pesa mais; depois nota/avaliações e desconto real."""
    comm_part = 0.6 * min(float(commission) / 40.0, 1.0)
    rating_part = 0.2 * (float(c.rating) / 5.0) if c.rating is not None else 0.1
    if c.rating_count is not None:
        rating_part *= min(c.rating_count / 100.0, 1.0) * 0.5 + 0.5
    discount_part = 0.0
    if c.original_price and c.original_price > c.reference_price:
        pct = float((c.original_price - c.reference_price) / c.original_price * 100)
        discount_part = 0.1 * min(pct / 40.0, 1.0)
    priority_bonus = 0.1 if commission >= PAID_PRIORITY else 0.0
    return round(comm_part + rating_part + discount_part + priority_bonus + adjust, 4)


def _cand_row(c: PaidCandidate, learn: CategoryLearning | None) -> dict:
    commission = _cand_commission(c)
    adjust = learn.adjust if learn else 0.0
    discount = None
    if c.original_price and c.original_price > c.reference_price:
        discount = round(float((c.original_price - c.reference_price) / c.original_price * 100), 1)
    return {
        "candidate_id": c.id, "marketplace": c.marketplace,
        "marketplace_label": MARKETPLACES[c.marketplace], "title": c.title,
        "category": c.category or "Sem categoria", "reference_price": c.reference_price,
        "commission_pct": c.commission_pct, "est_commission": commission,
        "estimate_note": "estimativa: preço de referência × percentual da categoria",
        "priority": commission >= PAID_PRIORITY, "affiliate_url": c.affiliate_url,
        "image_url": c.image_url, "rating": c.rating, "rating_count": c.rating_count,
        "discount_pct": discount, "learning_adjust": adjust,
        "learning_note": learn.note if learn else None,
        "score": _score(c, commission, adjust),
        "text_rule": AMAZON_TEXT_RULE if c.marketplace == "amazon" else None,
    }


def candidates(db: Session, *, limit: int = 20, now: datetime | None = None) -> dict:
    today = today_br(now)
    active, rejected = _blocked(db, today)
    learned = learning(db)
    excluded = {"em_teste_ativo": 0, "reprovado_recente": 0, "abaixo_do_piso": 0,
                "esgotado": 0}
    rows: list[dict] = []
    for c in db.execute(select(PaidCandidate).order_by(PaidCandidate.id)).scalars():
        if c.out_of_stock:
            excluded["esgotado"] += 1
        elif c.id in active:
            excluded["em_teste_ativo"] += 1
        elif c.id in rejected:
            excluded["reprovado_recente"] += 1
        elif _cand_commission(c) < PAID_FLOOR:
            excluded["abaixo_do_piso"] += 1   # segue só no orgânico
        else:
            rows.append(_cand_row(c, learned.get(_key(c))))
    rows.sort(key=lambda r: (not r["priority"], -r["score"], r["candidate_id"]))
    warning = None
    if not rows:
        warning = (f"Nenhum candidato passa no piso de R$ {PAID_FLOOR:.2f}. "
                   "Não baixei o critério: cadastre produtos com comissão estimada maior.")
    return {"candidates": rows[:limit], "total": len(rows), "excluded": excluded,
            "floor": PAID_FLOOR, "priority_from": PAID_PRIORITY, "warning": warning}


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


def add_items(db: Session, round_id: int, candidate_ids: list[int], *,
              started_on: date | None = None) -> list[PaidTestItem]:
    rnd = _get_round(db, round_id)
    if rnd.status != "OPEN":
        raise DomainError("rodada fechada: abra outra para testar mais produtos")
    active, _ = _blocked(db, today_br())
    added: list[PaidTestItem] = []
    for cid in candidate_ids:
        cand = db.get(PaidCandidate, cid)
        if cand is None:
            raise NotFound(f"candidato {cid} não existe")
        if cid in active:
            raise DomainError(f"candidato {cid} já está em teste ativo")
        if cand.out_of_stock:
            raise DomainError(f"candidato {cid} está esgotado")
        est = _cand_commission(cand)
        if est < PAID_FLOOR:
            raise DomainError(
                f"candidato {cid}: comissão estimada R$ {est} abaixo do piso de R$ {PAID_FLOOR}")
        item = PaidTestItem(round_id=rnd.id, candidate_id=cid,
                            started_on=started_on or rnd.started_on,
                            entry_price=cand.reference_price, est_commission=est)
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
    cand = db.get(PaidCandidate, item.candidate_id) if item.candidate_id else None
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
        "item_id": item.id, "candidate_id": item.candidate_id,
        "marketplace": cand.marketplace if cand else None,
        "marketplace_label": MARKETPLACES.get(cand.marketplace) if cand else None,
        "title": cand.title if cand else None, "category": cand.category if cand else None,
        "affiliate_url": cand.affiliate_url if cand else None, "status": item.status,
        "spend_alert": paid_test.spend_alert(spend, sales, item.est_commission),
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


def replacement(db: Session, round_id: int, now: datetime | None = None) -> dict:
    """Próximos da fila ML/Amazon para completar a rodada. Quem saiu não volta (a fila já o
    exclui)."""
    rnd = _get_round(db, round_id)
    active_in_round = db.execute(select(PaidTestItem).where(
        PaidTestItem.round_id == rnd.id, PaidTestItem.status == "ACTIVE")).scalars().all()
    need = max(rnd.target_size - len(active_in_round), 0)
    queue = candidates(db, limit=need, now=now) if need else {"candidates": []}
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
    out = []
    for learn in learning(db).values():
        out.append({
            "marketplace": learn.marketplace,
            "marketplace_label": MARKETPLACES.get(learn.marketplace, learn.marketplace),
            "category": learn.category, "items": learn.items,
            "clicks": learn.clicks, "spend": learn.spend, "sales": learn.sales,
            "real_commission": learn.real_commission, "roi": learn.roi,
            "score_adjust": learn.adjust, "note": learn.note})
    out.sort(key=lambda r: (-r["sales"], -r["clicks"]))
    return out


def finance(db: Session, *, days: int, today: date | None = None) -> list[dict]:
    """Gasto da campanha e comissão real lado a lado, por dia e por marketplace pago.

    Dia sem lançamento = None ("sem dado"), nunca R$ 0,00 inventado. Comissão real None quando
    o marketplace ainda não publicou. A Shopee orgânica fica no Financeiro (comissão sem gasto).
    """
    today = today or today_br()
    days = max(1, min(days, 365))
    since = today - timedelta(days=days - 1)
    rows = db.execute(
        select(PaidCandidate.marketplace, PaidTestDaily.day, func.sum(PaidTestDaily.spend),
               func.sum(PaidTestDaily.clicks), func.sum(PaidTestDaily.sales),
               func.sum(PaidTestDaily.real_commission),
               func.count(PaidTestDaily.real_commission))
        .join(PaidTestItem, PaidTestItem.id == PaidTestDaily.item_id)
        .join(PaidCandidate, PaidCandidate.id == PaidTestItem.candidate_id)
        .where(PaidTestDaily.day >= since, PaidTestDaily.day <= today)
        .group_by(PaidCandidate.marketplace, PaidTestDaily.day)
    ).all()
    data = {(m, d): (sp, cl, sa, rc, n) for m, d, sp, cl, sa, rc, n in rows}
    out = []
    for offset in range(days):
        day = today - timedelta(days=offset)
        entry: dict = {"date": day, "marketplaces": {}}
        for code, label in MARKETPLACES.items():
            hit = data.get((code, day))
            if hit is None:
                entry["marketplaces"][code] = {
                    "label": label, "spend": None, "clicks": None, "sales": None,
                    "real_commission": None}
            else:
                spend, clicks, sales, real, n_real = hit
                entry["marketplaces"][code] = {
                    "label": label, "spend": spend, "clicks": clicks, "sales": sales,
                    "real_commission": real if n_real else None}
        out.append(entry)
    return out
