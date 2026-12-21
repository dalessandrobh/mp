"""Calibra a comissão ESTIMADA pela taxa que a Shopee realmente pagou.

Por que existe: o percentual de comissão do catálogo (mediana 9%, até 19% e mais) é o anunciado,
e os pedidos reais pagaram 3% a 8% (média ponderada ~5%). Ordenar e filtrar pelo percentual
anunciado promete comissão que não chega no extrato.

Como calibra (fator k, de 0,2 a 1,0; nunca aumenta a estimativa):
* Com 5+ pedidos cujo produto está no catálogo: k = comissão paga ÷ (valor × taxa anunciada).
* Com menos que isso: k PROVISÓRIO = taxa média realmente paga ÷ mediana anunciada do catálogo
  (assume que os produtos comprados são típicos do catálogo).
* Sem pedidos válidos: k = 1 (sem calibração) e a tela avisa.
* Teto: o percentual calibrado nunca passa da MAIOR taxa que um item de pedido real já pagou
  (hoje 8%), porque percentual anunciado de 30% ou 48% nunca apareceu no extrato.
O dono pode fixar o fator em COMMISSION_CALIBRATION_FACTOR (por exemplo 0.55).
Pedido cancelado, inválido ou com fraude fica fora, como no Financeiro.
"""

from dataclasses import dataclass, replace
from decimal import Decimal
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.catalog import Product, ProductSnapshot
from app.models.metrics import ConversionRaw

MIN_MATCHED_ORDERS = 5
MIN_ORDERS = 3
K_MIN, K_MAX = Decimal("0.2"), Decimal("1.0")
EXCLUDED = frozenset({"CANCELLED", "INVALID", "REJECTED"})


@dataclass(frozen=True)
class Calibration:
    factor: Decimal
    source: str
    orders: int                       # pedidos válidos usados
    matched_orders: int               # pedidos com o produto no catálogo
    observed_rate: Decimal | None     # comissão paga ÷ valor dos pedidos
    catalog_median_rate: Decimal | None
    provisional: bool
    cap: Decimal | None = None        # teto de percentual: a maior taxa já paga por um item

    def apply(self, rate: Decimal | None) -> Decimal | None:
        if rate is None:
            return None
        effective = Decimal(rate) * self.factor
        return min(effective, self.cap) if self.cap is not None else effective


NEUTRAL = Calibration(Decimal("1"), "sem calibração", 0, 0, None, None, False)


def _items(db: Session) -> list[tuple[str, Decimal, Decimal, str]]:
    """(pedido, valor, comissão paga, id externo do produto) de cada item de pedido válido."""
    newest: dict[str, ConversionRaw] = {}
    for row in db.execute(select(ConversionRaw).where(
            ConversionRaw.external_order_id.is_not(None))).scalars():
        cur = newest.get(row.external_order_id)
        if cur is None or row.revision > cur.revision:
            newest[row.external_order_id] = row
    out = []
    for oid, row in newest.items():
        if (row.status or "").upper() in EXCLUDED or (row.fraud_status or "").upper() == "FRAUD":
            continue
        for order in (row.payload or {}).get("orders", []):
            for item in order.get("items", []):
                try:
                    amount = Decimal(str(item["actualAmount"]))
                    paid = Decimal(str(item["itemTotalCommission"]))
                except (KeyError, ArithmeticError):
                    continue
                if amount > 0:
                    out.append((oid, amount, paid, str(item.get("itemId"))))
    return out


def current(db: Session) -> Calibration:
    return _with_cap(_current(db), _items(db))


def _with_cap(c: Calibration, items: list) -> Calibration:
    """Teto = maior taxa paga por um item em pedido válido; só vale com pedidos suficientes."""
    if c.orders < MIN_ORDERS:
        return c
    top = max((i[2] / i[1] for i in items), default=None)
    return replace(c, cap=top.quantize(Decimal("0.0001")) if top is not None else None)


def _current(db: Session) -> Calibration:
    override = get_settings().commission_calibration_override
    items = _items(db)
    orders = {i[0] for i in items}
    total_amount = sum((i[1] for i in items), Decimal(0))
    observed = (sum((i[2] for i in items), Decimal(0)) / total_amount) if total_amount else None
    if override is not None:
        return Calibration(Decimal(override), "fixado pelo dono (COMMISSION_CALIBRATION_FACTOR)",
                           len(orders), 0, observed, None, False)
    if len(orders) < MIN_ORDERS or observed is None:
        return Calibration(NEUTRAL.factor, f"sem calibração: só {len(orders)} pedido(s) válido(s)",
                           len(orders), 0, observed, None, False)

    listed = dict(db.execute(
        select(Product.external_product_id, ProductSnapshot.commission_rate)
        .join(ProductSnapshot, ProductSnapshot.product_id == Product.id)
        .where(Product.external_product_id.in_({i[3] for i in items}),
               ProductSnapshot.commission_rate.is_not(None))
        .order_by(ProductSnapshot.captured_at, ProductSnapshot.id)
    ).all())   # o último snapshot de cada produto vence
    matched = [i for i in items if i[3] in listed and listed[i[3]] > 0]
    matched_orders = len({i[0] for i in matched})
    if matched_orders >= MIN_MATCHED_ORDERS:
        expected = sum((i[1] * listed[i[3]] for i in matched), Decimal(0))
        k = sum((i[2] for i in matched), Decimal(0)) / expected
        return Calibration(max(K_MIN, min(K_MAX, k)).quantize(Decimal("0.001")),
                           "pedidos com produto no catálogo", len(orders), matched_orders,
                           observed, None, False)

    latest = dict(db.execute(
        select(ProductSnapshot.product_id, ProductSnapshot.commission_rate)
        .where(ProductSnapshot.commission_rate.is_not(None))
        .order_by(ProductSnapshot.captured_at, ProductSnapshot.id)
    ).all())   # o último snapshot de cada produto vence
    rates = [r for r in latest.values() if r > 0]
    if not rates:
        return Calibration(NEUTRAL.factor, "sem calibração: catálogo sem percentuais",
                           len(orders), matched_orders, observed, None, False)
    med = Decimal(str(median(rates)))
    k = max(K_MIN, min(K_MAX, observed / med)).quantize(Decimal("0.001"))
    return Calibration(
        k, "provisório: taxa média paga ÷ mediana anunciada do catálogo "
           f"({matched_orders} pedido(s) com produto no catálogo; precisa de {MIN_MATCHED_ORDERS})",
        len(orders), matched_orders, observed, med, True)
