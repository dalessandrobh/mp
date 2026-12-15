"""Pedidos e comissão por dia, direto do relatório de conversão da Shopee.

Por que existe: o Financeiro lia só `performance_daily`, que soma por PRODUTO e por canal. Um pedido
que chega sem `sub_id` (o relatório traz `utmContent: "----"`, porque o clique veio de um link
gerado direto no app da Shopee) nunca entra ali, e a tela mostrava R$ 0,00 mesmo havendo venda. Aqui
cada pedido conta pelo dia dele, atribuído ou não, e a parte sem origem aparece separada.

Regras:
* Vale a revisão MAIS RECENTE de cada pedido (a Shopee reemite o pedido quando o status muda).
* Pedido cancelado ou com fraude fica fora da comissão.
* Dia sem dado é `None`, nunca 0: só vale zero onde um sync real e bem-sucedido cobriu o dia.
* ROI só existe quando o dia tem gasto medido E comissão.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain.enums import SettlementStatus
from app.models.metrics import ConversionRaw, PerformanceDaily
from app.models.paid_test import PaidTestDaily
from app.models.tracking import LinkClick
from app.services import consolidation_service

TZ = ZoneInfo("America/Sao_Paulo")
EXCLUDED_STATUS = frozenset({"CANCELLED", "INVALID", "REJECTED"})


@dataclass
class DayEarnings:
    date: date
    clicks: int | None
    orders: int | None
    order_value: Decimal | None
    commission_estimated: Decimal | None
    commission_settled: Decimal | None
    commission_unattributed: Decimal | None
    ad_spend: Decimal | None
    roi: Decimal | None
    covered: bool


def _latest_orders(db: Session, since: date, until: date) -> list[ConversionRaw]:
    """Uma linha por pedido: a revisão mais recente, dentro da janela."""
    newest = (
        select(
            ConversionRaw.external_order_id.label("oid"),
            func.max(ConversionRaw.revision).label("rev"),
        )
        .where(ConversionRaw.external_order_id.is_not(None))
        .group_by(ConversionRaw.external_order_id)
        .subquery()
    )
    return list(
        db.execute(
            select(ConversionRaw)
            .join(
                newest,
                (ConversionRaw.external_order_id == newest.c.oid)
                & (ConversionRaw.revision == newest.c.rev),
            )
            .where(ConversionRaw.conversion_date >= since, ConversionRaw.conversion_date <= until)
        ).scalars()
    )


def _counts(row: ConversionRaw) -> bool:
    status = (row.status or "").upper()
    fraud = (row.fraud_status or "").upper()
    return status not in EXCLUDED_STATUS and fraud != "FRAUD"


def daily(db: Session, *, days: int, today: date) -> list[DayEarnings]:
    days = max(1, min(days, 365))
    since = today - timedelta(days=days - 1)
    coverage = consolidation_service.load_coverage(db).conversions

    orders: dict[date, list[ConversionRaw]] = {}
    for row in _latest_orders(db, since, today):
        orders.setdefault(row.conversion_date, []).append(row)

    clicks = dict(
        db.execute(
            select(LinkClick.click_date, func.count())
            .where(LinkClick.click_date >= since, LinkClick.click_date <= today,
                   LinkClick.is_bot.is_(False))
            .group_by(LinkClick.click_date)
        ).all()
    )
    first_click = db.execute(select(func.min(LinkClick.click_date))).scalar_one_or_none()

    spend = dict(
        db.execute(
            select(PerformanceDaily.metric_date, func.sum(PerformanceDaily.ad_spend))
            .where(PerformanceDaily.metric_date >= since, PerformanceDaily.metric_date <= today,
                   PerformanceDaily.cost_data_available.is_(True))
            .group_by(PerformanceDaily.metric_date)
        ).all()
    )

    # Gasto lançado à mão na esteira de teste paga: vale nos dias em que o Ads (ainda em modo
    # de teste) não trouxe custo medido. Dia sem lançamento continua "sem dado" (None).
    manual = dict(
        db.execute(
            select(PaidTestDaily.day, func.sum(PaidTestDaily.spend))
            .where(PaidTestDaily.day >= since, PaidTestDaily.day <= today)
            .group_by(PaidTestDaily.day)
        ).all()
    )
    for day, value in manual.items():
        spend.setdefault(day, value)

    out: list[DayEarnings] = []
    for offset in range(days):
        day = today - timedelta(days=offset)
        rows = orders.get(day, [])
        covered = day in coverage or bool(rows)
        counted = [r for r in rows if _counts(r)]
        estimated = sum((r.commission_value or Decimal(0) for r in counted), Decimal(0))
        settled = sum(
            (r.commission_value or Decimal(0) for r in counted
             if r.settlement is SettlementStatus.SETTLED),
            Decimal(0),
        )
        orphan = sum(
            (r.commission_value or Decimal(0) for r in counted if not r.sub_id), Decimal(0)
        )
        measured_spend = spend.get(day)
        roi = None
        if covered and measured_spend:
            roi = ((estimated - measured_spend) / measured_spend).quantize(Decimal("0.0001"))
        out.append(DayEarnings(
            date=day,
            clicks=clicks.get(day, 0) if first_click is not None and day >= first_click else None,
            orders=len(counted) if covered else None,
            order_value=(
                sum((r.order_value or Decimal(0) for r in counted), Decimal(0)) if covered else None
            ),
            commission_estimated=estimated if covered else None,
            commission_settled=settled if covered else None,
            commission_unattributed=orphan if covered else None,
            ad_spend=measured_spend,
            roi=roi,
            covered=covered,
        ))
    return out
