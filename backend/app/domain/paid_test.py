"""Recomendação para cada produto da esteira de teste paga. Regra pura, sem banco.

O sistema só RECOMENDA; quem decide é o dono. O ponto de equilíbrio vem da conta simples:
cada clique custa `custo/clique` e cada venda paga `comissão`, então a conversão mínima para
empatar é custo/clique ÷ comissão. O corte usa comissão/10 (conversão de 10%) como teto de
quanto um clique pode custar.

Ordem das regras (a primeira que vale decide):
  1. esgotou ou a comissão estimada furou o piso (R$ 12) -> SAI
  2. vendeu 2 ou mais                  -> ESCALA (orçamento próprio, aguarda o dono)
  3. vendeu 1                          -> FICA
  4. menos de 100 impressões em 2 dias -> TROCAR (sem dado: NÃO conta como reprovado)
  5. 0 clique com 500+ impressões      -> SAI
  6. custo/clique > comissão/10 após 30+ cliques ou 4 dias -> SAI
  7. custo/clique <= comissão/10 com cliques crescendo     -> FICA
  8. o resto                           -> AGUARDAR
"""

from dataclasses import dataclass
from decimal import Decimal

CPC_DIVISOR = 10
MIN_CLICKS = 30
MIN_DAYS = 4
NO_CLICK_IMPRESSIONS = 500
LOW_IMPRESSIONS = 100
LOW_IMPRESSIONS_DAYS = 2

PAID_FLOOR = Decimal("12.00")      # piso de comissão estimada para entrar na fila paga
PAID_PRIORITY = Decimal("20.00")   # a partir daqui o candidato é prioridade
SPEND_ALERT_MULTIPLES = (1, 2, 3)  # alerta ao gastar 1x/2x/3x a comissão estimada sem vender

ESCALA, FICA, SAI, TROCAR, AGUARDAR = "ESCALA", "FICA", "SAI", "TROCAR", "AGUARDAR"
# O que o dono grava (TROCAR vira TROCA: sai da rodada sem ficar marcado como reprovado).
OWNER_DECISIONS = ("FICA", "SAI", "ESCALA", "TROCA")


@dataclass(frozen=True)
class Stats:
    days: int                      # dias desde que o produto entrou no teste (inclusive)
    impressions: int
    clicks: int
    spend: Decimal
    sales: int
    commission: Decimal | None     # comissão estimada por venda, em R$
    daily_clicks: tuple[int, ...] = ()   # cliques por dia, do mais antigo ao mais novo
    out_of_stock: bool = False
    price_increased: bool = False   # o dono marcou que o preço mudou


@dataclass(frozen=True)
class Recommendation:
    code: str
    label: str
    reason: str
    cpc: Decimal | None
    breakeven_cvr: Decimal | None   # conversão necessária = custo/clique ÷ comissão


def cost_per_click(spend: Decimal, clicks: int) -> Decimal | None:
    if clicks <= 0:
        return None
    return (Decimal(spend) / clicks).quantize(Decimal("0.0001"))


def breakeven(cpc: Decimal | None, commission: Decimal | None) -> Decimal | None:
    if cpc is None or not commission or commission <= 0:
        return None
    return (cpc / commission).quantize(Decimal("0.0001"))


def clicks_growing(daily: tuple[int, ...]) -> bool:
    """Cliques da metade recente >= os da metade antiga (e há clique). Precisa de 2+ dias."""
    if len(daily) < 2 or sum(daily) <= 0:
        return False
    half = len(daily) // 2
    return sum(daily[len(daily) - half:]) >= sum(daily[:half])


def _money(value: Decimal) -> str:
    return f"R$ {value:.2f}".replace(".", ",")


def recommend(s: Stats) -> Recommendation:
    cpc = cost_per_click(s.spend, s.clicks)
    be = breakeven(cpc, s.commission)

    def rec(code: str, label: str, reason: str) -> Recommendation:
        return Recommendation(code, label, reason, cpc, be)

    if s.out_of_stock:
        return rec(SAI, "Sai", "esgotou")
    if s.commission is not None and s.commission < PAID_FLOOR:
        return rec(SAI, "Sai",
                   f"a comissão estimada caiu para {_money(s.commission)}, abaixo do piso "
                   f"de {_money(PAID_FLOOR)}")
    if s.price_increased:
        return rec(SAI, "Sai", "o dono marcou que o preço mudou e furou o piso")
    if s.sales >= 2:
        return rec(ESCALA, "Escala",
                   f"vendeu {s.sales}: recomendo orçamento próprio, aguardando aprovação do dono")
    if s.sales == 1:
        return rec(FICA, "Fica", "vendeu 1")
    if s.days >= LOW_IMPRESSIONS_DAYS and s.impressions < LOW_IMPRESSIONS:
        return rec(TROCAR, "Trocar (sem teste)",
                   f"só {s.impressions} impressões em {s.days} dias: o anúncio não rodou, "
                   "troco sem marcar como reprovado")
    if s.clicks == 0 and s.impressions >= NO_CLICK_IMPRESSIONS:
        return rec(SAI, "Sai", f"0 clique com {s.impressions} impressões")
    if not s.commission or s.commission <= 0:
        return rec(AGUARDAR, "Aguardar", "sem comissão estimada para comparar")
    limit = (s.commission / CPC_DIVISOR).quantize(Decimal("0.0001"))
    if cpc is not None and (s.clicks >= MIN_CLICKS or s.days >= MIN_DAYS) and cpc > limit:
        return rec(SAI, "Sai",
                   f"custo/clique {_money(cpc)} acima de comissão/10 ({_money(limit)}) "
                   f"após {s.clicks} cliques e {s.days} dias")
    if cpc is not None and cpc <= limit and clicks_growing(s.daily_clicks):
        return rec(FICA, "Fica",
                   f"custo/clique {_money(cpc)} dentro de comissão/10 ({_money(limit)}) "
                   "e cliques crescendo")
    return rec(AGUARDAR, "Aguardar", "ainda sem dado para decidir")


def spend_alert(spend: Decimal, sales: int, commission: Decimal | None) -> str | None:
    """Teto de gasto por teste: avisa ao gastar 1x, 2x, 3x a comissão estimada sem vender."""
    if sales > 0 or not commission or commission <= 0:
        return None
    reached = [m for m in SPEND_ALERT_MULTIPLES if spend >= commission * m]
    if not reached:
        return None
    return (f"gasto {_money(spend)} já passou de {reached[-1]}x a comissão estimada "
            f"({_money(commission)}) sem nenhuma venda")
