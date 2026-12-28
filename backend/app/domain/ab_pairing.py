"""Pareamento do teste direto × hub: dois produtos parecidos, um em cada grupo.

O teste mede o CAMINHO (link direto × hub), não o produto. Por isso o par tem de ser de preço e
tema parecidos, e o grupo de cada um sai de um sorteio gravado (semente fixa: o mesmo dia,
o mesmo teste e o mesmo par dão o mesmo sorteio, então reexecutar não troca o grupo).
Funções puras.
"""

import random
from dataclasses import dataclass
from decimal import Decimal

DIRECT, HUB = "direto", "hub"
PRICE_BAND = Decimal("1.35")      # o mais caro do par custa até 35% mais que o mais barato
LOOKAHEAD = 12                    # candidatos olhados depois do primeiro


@dataclass(frozen=True)
class Candidate:
    product_id: int
    theme: str
    price: Decimal


def _ratio(a: Decimal, b: Decimal) -> Decimal:
    low, high = sorted((a, b))
    return high / low if low > 0 else Decimal("999")


def quality(a: Candidate, b: Candidate) -> str:
    same_theme = a.theme == b.theme
    close = _ratio(a.price, b.price) <= PRICE_BAND
    if same_theme and close:
        return "tema e preço"
    if close:
        return "preço"
    if same_theme:
        return "tema"
    return "só ranking"


def pick_pair(ranked: list[Candidate]) -> tuple[Candidate, Candidate, str] | None:
    """O melhor da fila e o mais parecido entre os próximos. None se não houver dois."""
    if len(ranked) < 2:
        return None
    first, rest = ranked[0], ranked[1 : 1 + LOOKAHEAD]
    second = min(
        rest,
        key=lambda c: (c.theme != first.theme, _ratio(first.price, c.price) > PRICE_BAND,
                       _ratio(first.price, c.price)),
    )
    return first, second, quality(first, second)


def draw_groups(seed: str) -> tuple[str, str]:
    """(grupo do primeiro, grupo do segundo). Sorteio reprodutível pela semente."""
    first = DIRECT if random.Random(seed).random() < 0.5 else HUB
    return first, (HUB if first == DIRECT else DIRECT)
