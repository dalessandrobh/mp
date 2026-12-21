"""Quanto um produto vale para o "Pin do dia": comissão em R$ por venda vem primeiro.

A meta é renda de comissão, e produto de R$ 15–25 rende R$ 1–2 por venda: chegar perto de
R$ 10 mil por mês exigiria milhares de vendas com o tráfego de um pin. Por isso o piso e o peso
maior vão para a COMISSÃO ESTIMADA (preço × percentual), e não para desconto e vendidos.

Regra pura, sem banco. Os pesos e limites são decisão de produto: mudar aqui muda a seleção.
"""

import math
from dataclasses import dataclass
from decimal import Decimal

MIN_COMMISSION = Decimal("5.00")        # abaixo disso o produto não entra
PRIORITY_COMMISSION = Decimal("10.00")  # a partir daqui passa na frente
MIN_RATING = Decimal("4.7")
# A API não traz a contagem de avaliações (`rating_count` vem nulo em todos os produtos), e nota
# 5,00 com poucas vendas quase sempre é amostra minúscula. Vendidos é o substituto disponível.
MIN_SALES = 100
MAX_PER_SHOP_PER_DAY = 2  # evita um pacote inteiro de uma loja só
PRICE_PREFERRED_MIN = Decimal("60")
PRICE_PREFERRED_MAX = Decimal("400")

# Pesos do score (somam 1,0). Comissão tem o maior peso (60%); o resto divide os 40%.
W_COMMISSION = 0.60
W_RATING = 0.10
W_SALES = 0.12
W_DISCOUNT = 0.10
W_NICHE = 0.08

COMMISSION_SATURATION = 20.0   # R$ a partir do qual mais comissão não soma mais
SALES_SATURATION = 20_000      # vendidos a partir do qual não soma mais
DISCOUNT_SATURATION = 0.5      # desconto de 50% ou mais conta como cheio


@dataclass(frozen=True)
class PinScore:
    commission: Decimal
    score: float
    priority: bool


def commission_estimate(price: Decimal | None, rate: Decimal | None,
                        factor: Decimal = Decimal(1),
                        cap: Decimal | None = None) -> Decimal | None:
    """Comissão estimada em R$ = preço × percentual (a fração anunciada, 0,14) × fator.

    `factor` é a calibração pela taxa realmente paga (services/commission_calibration.py); 1 =
    percentual anunciado, sem calibrar. `cap` é o teto de percentual: a maior taxa que um pedido
    real já pagou (nenhum pedido pagou mais que isso, então prometer mais seria chute).
    """
    if price is None or rate is None:
        return None
    effective = Decimal(rate) * Decimal(factor)
    if cap is not None:
        effective = min(effective, Decimal(cap))
    return (Decimal(price) * effective).quantize(Decimal("0.01"))


def rejection(
    *, price: Decimal | None, commission: Decimal | None, rating: Decimal | None,
    sales_volume: int | None = None,
) -> str | None:
    """Por que o produto não entra, ou None se passa nos pisos."""
    if price is None:
        return "sem preço"
    if commission is None:
        return "sem comissão informada"
    if commission < MIN_COMMISSION:
        return "comissão abaixo do piso"
    if rating is None or Decimal(rating) < MIN_RATING:
        return "nota abaixo do mínimo"
    if sales_volume is None or sales_volume < MIN_SALES:
        return "poucas vendas para confiar na nota"
    return None


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def score(
    *,
    commission: Decimal,
    rating: Decimal | None,
    sales_volume: int | None,
    price: Decimal | None,
    original_price: Decimal | None,
    niche: int,
) -> PinScore:
    """`niche`: 0 categoria preferida, 1 neutra, 2 desencorajada (content_fit.category_penalty)."""
    c = _clamp(float(commission) / COMMISSION_SATURATION)
    r = _clamp((float(rating or 0) - float(MIN_RATING)) / (5.0 - float(MIN_RATING)))
    s = _clamp(math.log10(1 + max(sales_volume or 0, 0)) / math.log10(1 + SALES_SATURATION))
    d = 0.0
    if price is not None and original_price and original_price > price:
        d = _clamp(float((original_price - price) / original_price) / DISCOUNT_SATURATION)
    n = {0: 1.0, 1: 0.5}.get(niche, 0.0)
    total = W_COMMISSION * c + W_RATING * r + W_SALES * s + W_DISCOUNT * d + W_NICHE * n
    return PinScore(commission=commission, score=round(total, 4),
                    priority=commission >= PRIORITY_COMMISSION)
