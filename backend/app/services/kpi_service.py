"""KPI semanal: cliques de saída por canal por semana, contra a escada da meta.

De onde vem cada número (e por quê):

* **Hub e variantes `...hub`:** o clique de saída passa pelo nosso redirect, então o MP mede
  sozinho (`hub_clicks`, só humano e único por visitante e dia).
* **Pinterest, Facebook, Instagram e demais:** o pin vai direto para o link da Shopee, então o
  clique de saída vem do relatório da Shopee importado a cada 3 dias. Sem relatório, cai nos
  cliques que o MP mediu (pins antigos, que ainda passavam pelo /go/).
* Linha do relatório sem sub_id nosso entra em "Sem canal": é número real, mas sem dono.

Nunca se soma as duas fontes do mesmo canal na mesma semana: seria contar o clique duas vezes.
Sem dado é `None`, nunca zero. A semana começa na segunda, no fuso de Brasília.
"""

from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain import channels
from app.models.hub import HubClick
from app.models.tracking import LinkClick, ShopeeReportRow
from app.services.click_service import TZ

# Cliques de saída por semana: de hoje (~1,5) até a meta de R$ 10 mil/mês (~5.800).
LADDER = (1.5, 100, 500, 1000, 2500, 5800)
NO_CHANNEL = "sem_canal"


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _ratio(num, den):
    return None if not den else num / den


def weekly(db: Session, *, weeks: int = 8, today: date | None = None) -> dict:
    today = today or datetime.now(TZ).date()
    first = week_start(today) - timedelta(weeks=weeks - 1)

    mp: dict[tuple[date, str], int] = defaultdict(int)
    clicks = db.execute(
        select(LinkClick.click_date, LinkClick.channel, func.count())
        .where(LinkClick.click_date >= first, LinkClick.is_bot.is_(False),
               LinkClick.is_unique.is_(True))
        .group_by(LinkClick.click_date, LinkClick.channel)
    ).all()
    for day, channel, n in clicks:
        mp[(week_start(day), channel)] += n

    # Clique de saída do hub: cada oferta (inclusive ML e Amazon, que não têm link nosso).
    for day, n in db.execute(
        select(HubClick.click_date, func.count())
        .where(HubClick.click_date >= first, HubClick.is_bot.is_(False),
               HubClick.is_unique.is_(True))
        .group_by(HubClick.click_date)
    ).all():
        mp[(week_start(day), channels.HUB)] += n

    rep: dict[tuple[date, str], dict] = defaultdict(
        lambda: {"clicks": 0, "orders": 0, "commission": Decimal(0)})
    for row in db.execute(select(ShopeeReportRow).where(ShopeeReportRow.day >= first)
                          ).scalars():
        cell = rep[(week_start(row.day), row.channel or NO_CHANNEL)]
        cell["clicks"] += row.clicks
        cell["orders"] += row.orders
        cell["commission"] += row.commission

    out_weeks = []
    for i in range(weeks):
        start = first + timedelta(weeks=i)
        codes = sorted({c for (w, c) in list(mp) + list(rep) if w == start})
        rows = []
        total_exit = total_orders = 0
        total_commission = Decimal(0)
        has_any = False
        for code in codes:
            mp_clicks = mp.get((start, code))
            report = rep.get((start, code))
            if channels.measured_by_mp(code):
                exit_clicks = mp_clicks
            elif report is not None:
                exit_clicks = report["clicks"]
            else:
                exit_clicks = mp_clicks
            rows.append({
                "channel": code,
                "label": channels.label(None if code == NO_CHANNEL else code),
                "exit_clicks": exit_clicks,
                "mp_clicks": mp_clicks,
                "report_clicks": report["clicks"] if report else None,
                "orders": report["orders"] if report else None,
                "commission": str(report["commission"]) if report else None,
            })
            if exit_clicks is not None:
                total_exit += exit_clicks
                has_any = True
            if report:
                total_orders += report["orders"]
                total_commission += report["commission"]
        out_weeks.append({
            "week_start": start.isoformat(),
            "exit_clicks": total_exit if has_any else None,
            "orders": total_orders if rows else None,
            "commission": str(total_commission) if rows else None,
            "conversion": _ratio(total_orders, total_exit) if has_any else None,
            "avg_commission": (
                str((total_commission / total_orders).quantize(Decimal("0.01")))
                if total_orders else None),
            "channels": rows,
        })

    current = next((w["exit_clicks"] for w in reversed(out_weeks)
                    if w["exit_clicks"] is not None), None)
    step = next((s for s in LADDER if current is None or current < s), LADDER[-1])
    return {
        "weeks": out_weeks,
        "ladder": list(LADDER),
        "latest_exit_clicks": current,
        "next_step": step,
        "pct_of_next_step": None if current is None else round(100 * current / step, 1),
        "last_report_day": _last_report_day(db),
    }


def _last_report_day(db: Session) -> str | None:
    day = db.execute(select(func.max(ShopeeReportRow.day))).scalar_one_or_none()
    return day.isoformat() if day else None
