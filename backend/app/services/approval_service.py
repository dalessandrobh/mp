"""Fila de aprovação de pins: o MP propõe, a pessoa decide, pin a pin.

Regra 4.3 das Diretrizes de Desenvolvedor do Pinterest: o app não pode "enable end users to
automatically initiate actions without specifically considering each action"; para um
agendador, "the end user must choose each Pin to be published". Até aqui o workflow 04
publicava sozinho até 10 pins por dia, escolhidos por algoritmo — exatamente o que a regra
descreve. Agora o algoritmo só **propõe**: um criativo só é publicado se existe uma decisão
APPROVED, gravada por um humano autenticado no painel.

Duas escolhas de desenho que importam:

* **A decisão é append-only e a mais recente vale.** Mudar de ideia é uma linha nova. O
  histórico de quem aprovou o quê não se perde, e não existe UPDATE a proteger.
* **Quem decide é sempre `human:<email>`.** Os endpoints de decisão exigem o JWT do painel;
  a chave do n8n é recusada. Se o n8n pudesse aprovar, o workflow aprovaria os próprios pins
  e a fila viraria decoração.

A aprovação NÃO contorna o guarda de réplica: um criativo aprovado de produto suspeito
continua barrado na publicação. A pessoa pode errar o clique; o guarda não pode.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import DomainError, NotFound
from app.domain import brand_risk, pin_score
from app.models.catalog import Product
from app.models.content import Creative
from app.models.social import PinSheetState, PublishApproval, SocialPost
from app.models.tracking import AffiliateLink
from app.services import commission_calibration, risk_service
from app.services._funnel_queries import latest_snapshot
from app.services.content_service import FORMAT, TZ
from app.services.publishing_constants import (
    CHANNEL,
    DECISION_APPROVED,
    DECISIONS,
    WINDOW_DAYS,
)

# Estados mostrados na fila. PENDING = sem decisão; os demais vêm da decisão ou do post.
PENDING = "PENDING"
SHEET_ERROR = "SHEET_ERROR"  # a planilha marcou Erro: a automação não conseguiu publicar


@dataclass(frozen=True)
class QueueItem:
    creative_id: int
    product_id: int
    title: str | None
    price: str | None
    commission_value: str | None
    image_url: str | None
    headline: str | None
    caption: str | None
    created_at: datetime
    status: str  # PENDING | APPROVED | REJECTED | PUBLISHED | BLOCKED | FAILED
    risk_blocked: bool
    risk_reason: str | None
    # Critérios do "Pin do dia" aplicados também à fila (o pin antigo não passa batido).
    commission: str | None = None        # comissão estimada em R$ (preço × percentual)
    priority: bool = False               # comissão >= R$ 8
    eligible: bool = True
    ineligible_reason: str | None = None
    possible_duplicate: str | None = None  # aviso; NUNCA bloqueia


def window_start(now: datetime, days: int = WINDOW_DAYS) -> datetime:
    today = now.astimezone(TZ).date()
    return datetime.combine(today - timedelta(days=days - 1), datetime.min.time(), TZ)


def candidates(db: Session, *, now: datetime) -> list[Creative]:
    """Criativos da janela, do mais novo para o mais antigo."""
    return list(
        db.execute(
            select(Creative)
            .where(Creative.format == FORMAT, Creative.created_at >= window_start(now))
            .order_by(Creative.id.desc())
        ).scalars()
    )


def latest_decisions(db: Session, *, channel: str, creative_ids: list[int]) -> dict[int, str]:
    """Decisão vigente por criativo: a linha de maior id vence."""
    if not creative_ids:
        return {}
    decisions: dict[int, str] = {}
    rows = db.execute(
        select(PublishApproval.creative_id, PublishApproval.decision)
        .where(PublishApproval.channel == channel, PublishApproval.creative_id.in_(creative_ids))
        .order_by(PublishApproval.id)
    )
    for creative_id, decision in rows:
        decisions[creative_id] = decision
    return decisions


def approved_ids(db: Session, *, channel: str, creative_ids: list[int]) -> set[int]:
    decisions = latest_decisions(db, channel=channel, creative_ids=creative_ids)
    return {cid for cid, decision in decisions.items() if decision == DECISION_APPROVED}


def _posts_by_creative(db: Session, *, channel: str, creative_ids: list[int]) -> dict[int, str]:
    if not creative_ids:
        return {}
    return dict(
        db.execute(
            select(SocialPost.creative_id, SocialPost.status).where(
                SocialPost.channel == channel, SocialPost.creative_id.in_(creative_ids)
            )
        ).all()
    )


def _sheet_errors(db: Session, creative_ids: list[int]) -> set[int]:
    """Pins que a planilha marca como Erro (a automação que publica não conseguiu)."""
    if not creative_ids:
        return set()
    return set(db.execute(
        select(PinSheetState.creative_id).where(
            PinSheetState.creative_id.in_(creative_ids), PinSheetState.sheet_status == "ERRO")
    ).scalars())


def eligibility(snapshot, *, has_link: bool,
                factor: Decimal = Decimal(1),
                cap: Decimal | None = None) -> tuple[Decimal | None, bool, str | None]:
    """(comissão estimada, prioridade, motivo de não passar). Mesmos pisos do Pin do dia.

    Estoque a Shopee não informa (vem nulo): só barra quando o dado existe e é zero.
    """
    if snapshot is None or snapshot.price is None:
        return None, False, "sem preço"
    commission = pin_score.commission_estimate(
        snapshot.price, snapshot.commission_rate, factor, cap)
    if not has_link:
        return commission, False, "sem link orgânico"
    if snapshot.stock is not None and snapshot.stock <= 0:
        return commission, False, "sem estoque"
    if not pin_score.PRICE_PREFERRED_MIN <= snapshot.price <= pin_score.PRICE_PREFERRED_MAX:
        return commission, False, "preço fora de R$ 60–400"
    reason = pin_score.rejection(
        price=snapshot.price, commission=commission, rating=snapshot.rating,
        sales_volume=snapshot.sales_volume,
    )
    priority = commission is not None and commission >= pin_score.PRIORITY_COMMISSION
    return commission, priority and reason is None, reason


def _pin_links(db: Session, creative_ids: list[int]) -> set[int]:
    if not creative_ids:
        return set()
    return set(db.execute(
        select(AffiliateLink.creative_id).where(
            AffiliateLink.creative_id.in_(creative_ids), AffiliateLink.channel == CHANNEL,
            AffiliateLink.revoked_at.is_(None))
    ).scalars())


def _normal_title(title: str | None) -> str:
    return " ".join((title or "").casefold().split())[:40]


def _duplicates(items: list["QueueItem"]) -> dict[int, str]:
    """Avisos de possível duplicata (mesmo produto ou título muito parecido). Não bloqueia."""
    by_product: dict[int, list[int]] = {}
    by_title: dict[str, list[int]] = {}
    for i in items:
        by_product.setdefault(i.product_id, []).append(i.creative_id)
        if i.title:
            by_title.setdefault(_normal_title(i.title), []).append(i.creative_id)
    notes: dict[int, str] = {}
    for i in items:
        same = [c for c in by_product[i.product_id] if c != i.creative_id]
        similar = [c for c in by_title.get(_normal_title(i.title), [])
                   if c != i.creative_id and c not in same]
        if same:
            notes[i.creative_id] = "mesmo produto em outro pin (#" + ", #".join(
                map(str, same)) + ")"
        elif similar:
            notes[i.creative_id] = "título parecido com o pin #" + ", #".join(
                map(str, similar))
    return notes


def batch_summary(items: list["QueueItem"]) -> dict:
    """Lote a decidir: pendentes que passam nos pisos. Soma e média da comissão estimada."""
    pool = [i for i in items if i.status == PENDING and i.eligible and i.commission]
    values = [Decimal(i.commission) for i in pool]
    total = sum(values, Decimal(0))
    pending = [i for i in items if i.status == PENDING]
    warning = None
    if pending and not pool:
        warning = (
            "Nenhum pin pendente passa nos critérios (comissão a partir de R$ 5,00, nota 4,7+, "
            "preço R$ 60–400, com link orgânico). Não afrouxei nada."
        )
    return {
        "eligible_pending": len(pool),
        "ineligible_pending": len(pending) - len(pool),
        "commission_sum": str(total.quantize(Decimal("0.01"))),
        "commission_mean": str((total / len(values)).quantize(Decimal("0.01"))) if values
        else None,
        "warning": warning,
    }


def awaiting_count(db: Session, *, channel: str = CHANNEL, now: datetime | None = None) -> int:
    """Criativos que ainda esperam uma decisão (sem decisão e sem post)."""
    now = now or datetime.now(UTC)
    ids = [c.id for c in candidates(db, now=now)]
    decided = latest_decisions(db, channel=channel, creative_ids=ids)
    posted = _posts_by_creative(db, channel=channel, creative_ids=ids)
    failed = _sheet_errors(db, ids)
    return sum(1 for i in ids if i not in decided and i not in posted and i not in failed)


def queue(
    db: Session,
    *,
    channel: str = CHANNEL,
    now: datetime | None = None,
    price_ceiling: float = brand_risk.DEFAULT_PRICE_CEILING,
    brand_categories: frozenset[str] = frozenset(),
) -> list[QueueItem]:
    now = now or datetime.now(UTC)
    creatives = candidates(db, now=now)
    ids = [c.id for c in creatives]
    decided = latest_decisions(db, channel=channel, creative_ids=ids)
    posted = _posts_by_creative(db, channel=channel, creative_ids=ids)
    failed = _sheet_errors(db, ids)
    with_link = _pin_links(db, ids)
    cal = commission_calibration.current(db)
    factor, cap = cal.factor, cal.cap

    items: list[QueueItem] = []
    for creative in creatives:
        product = db.get(Product, creative.product_id)
        snapshot = latest_snapshot(db, creative.product_id) if product else None

        verdict = (
            risk_service.assess_product(
                db, product, price_ceiling=price_ceiling, brand_categories=brand_categories
            )
            if product
            else brand_risk.assess(
                brand_risk.RiskInput(title=None, price=None, category_id=None),
                price_ceiling=price_ceiling,
                brand_categories=brand_categories,
            )
        )
        # O post, quando existe, é fato consumado e prevalece sobre a decisão.
        commission, priority, reason = eligibility(
            snapshot, has_link=creative.id in with_link, factor=factor, cap=cap)
        status = posted.get(creative.id) or (
            SHEET_ERROR if creative.id in failed else None
        ) or decided.get(creative.id) or PENDING
        items.append(
            QueueItem(
                creative_id=creative.id,
                product_id=creative.product_id,
                title=product.title if product else None,
                price=str(snapshot.price) if snapshot and snapshot.price is not None else None,
                commission_value=(
                    str(snapshot.commission_value)
                    if snapshot and snapshot.commission_value is not None
                    else None
                ),
                image_url=product.image_url if product else None,
                headline=creative.headline,
                caption=creative.primary_text,
                created_at=creative.created_at,
                status=status,
                risk_blocked=verdict.blocked,
                risk_reason=verdict.reason_code if verdict.blocked else None,
                commission=str(commission) if commission is not None else None,
                priority=priority,
                eligible=reason is None,
                ineligible_reason=reason,
            )
        )
    notes = _duplicates(items)
    return [
        QueueItem(**{**i.__dict__, "possible_duplicate": notes.get(i.creative_id)})
        for i in items
    ]


@dataclass
class DecisionResult:
    recorded: int = 0
    unchanged: int = 0
    already_posted: int = 0


def decide(
    db: Session,
    *,
    creative_ids: list[int],
    decision: str,
    actor: str,
    channel: str = CHANNEL,
    now: datetime | None = None,
) -> DecisionResult:
    """Grava a decisão de uma pessoa. `actor` precisa ser `human:<email>`.

    A checagem do prefixo é a trava de última instância: mesmo que alguém ligue um endpoint
    errado a esta função, o n8n (ator "n8n") não consegue aprovar.
    """
    if not actor.startswith("human:"):
        raise DomainError("Só uma pessoa autenticada no painel pode aprovar a publicação")
    if decision not in DECISIONS:
        raise DomainError(f"decisão inválida: {decision!r}")
    ids = list(dict.fromkeys(creative_ids))
    if not ids:
        raise DomainError("nenhum criativo informado")

    now = now or datetime.now(UTC)
    creatives = {
        c.id: c
        for c in db.execute(
            select(Creative).where(Creative.id.in_(ids), Creative.format == FORMAT)
        ).scalars()
    }
    missing = [i for i in ids if i not in creatives]
    if missing:
        raise NotFound(f"criativo(s) inexistente(s): {missing}")

    current = latest_decisions(db, channel=channel, creative_ids=ids)
    posted = _posts_by_creative(db, channel=channel, creative_ids=ids)

    result = DecisionResult()
    for creative_id in ids:
        if creative_id in posted:
            result.already_posted += 1  # já saiu (ou foi barrado): decisão não muda mais nada
            continue
        if current.get(creative_id) == decision:
            result.unchanged += 1
            continue
        db.add(
            PublishApproval(
                creative_id=creative_id,
                product_id=creatives[creative_id].product_id,
                channel=channel,
                decision=decision,
                decided_by=actor,
            )
        )
        result.recorded += 1
    db.flush()
    return result
