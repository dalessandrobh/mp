"""Medição por pin: o que foi gerado e, depois, cliques de saída e vendas importados.

O MP grava, na geração do pin: data, produto, preço, comissão estimada, board, tema e link.
Cliques de saída do Pinterest e vendas chegam depois, por importação manual (o MP ainda não lê
essa métrica): enquanto não vêm, ficam nulos e o EPC fica "sem dado", nunca zero.
EPC = comissão por clique = comissão real ÷ cliques de saída (só com clique > 0).
"""

from collections import defaultdict
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import DomainError, NotFound
from app.models.catalog import Product
from app.models.content import Creative
from app.models.social import PinMeasurement


def record(db: Session, *, creative_id: int, product_id: int, day: date, price: Decimal | None,
           est_commission: Decimal | None, board: str | None, theme: str,
           link: str | None) -> PinMeasurement:
    row = db.get(PinMeasurement, creative_id)
    if row is None:
        row = PinMeasurement(creative_id=creative_id, product_id=product_id, day=day,
                             theme=theme)
        db.add(row)
    row.price, row.est_commission, row.board, row.theme, row.link = (
        price, est_commission, board, theme, link)
    db.flush()
    return row


def import_numbers(db: Session, creative_id: int, *, outbound_clicks: int | None,
                   sales: int | None, real_commission: Decimal | None) -> PinMeasurement:
    row = db.get(PinMeasurement, creative_id)
    if row is None:
        if db.get(Creative, creative_id) is None:
            raise NotFound(f"pin {creative_id} não existe")
        raise NotFound(f"pin {creative_id} foi gerado antes da medição: sem linha para importar")
    if any(v is not None and v < 0 for v in (outbound_clicks, sales, real_commission)):
        raise DomainError("números não podem ser negativos")
    if sales and outbound_clicks is not None and sales > outbound_clicks:
        raise DomainError("vendas não podem passar dos cliques de saída")
    row.outbound_clicks, row.sales, row.real_commission = outbound_clicks, sales, real_commission
    row.imported_at = datetime.now(UTC)
    db.flush()
    return row


def _epc(commission: Decimal | None, clicks: int | None) -> Decimal | None:
    if commission is None or not clicks:
        return None
    return (commission / clicks).quantize(Decimal("0.0001"))


def summary(db: Session, by: str) -> list[dict]:
    """Agrupa por `theme` ou `product`: pins, comissão estimada, cliques, vendas, EPC."""
    if by not in ("theme", "product"):
        raise DomainError("agrupe por theme ou product")
    rows = db.execute(select(PinMeasurement, Product.title).join(
        Product, Product.id == PinMeasurement.product_id)).all()
    acc: dict = defaultdict(lambda: {"pins": 0, "est": Decimal(0), "clicks": None, "sales": None,
                                     "real": None, "label": None})
    for m, title in rows:
        key = m.theme if by == "theme" else m.product_id
        a = acc[key]
        a["label"] = m.theme if by == "theme" else title
        a["pins"] += 1
        a["est"] += m.est_commission or Decimal(0)
        if m.outbound_clicks is not None:
            a["clicks"] = (a["clicks"] or 0) + m.outbound_clicks
        if m.sales is not None:
            a["sales"] = (a["sales"] or 0) + m.sales
        if m.real_commission is not None:
            a["real"] = (a["real"] or Decimal(0)) + m.real_commission
    out = [{"key": k, "label": a["label"], "pins": a["pins"], "est_commission": a["est"],
            "outbound_clicks": a["clicks"], "sales": a["sales"], "real_commission": a["real"],
            "epc": _epc(a["real"], a["clicks"])} for k, a in acc.items()]
    out.sort(key=lambda r: (-(r["outbound_clicks"] or 0), -r["pins"]))
    return out
