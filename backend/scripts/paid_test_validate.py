"""Validação da esteira de teste paga (Mercado Livre e Amazon). NADA é gravado.

Uso (no servidor): $RUN = $COMPOSE run --rm -T -e PYTHONPATH=/srv backend python
  $RUN scripts/paid_test_validate.py queue
  $RUN scripts/paid_test_validate.py echo
  $RUN scripts/paid_test_validate.py simulate < x.json
  $RUN scripts/paid_test_validate.py shopee

queue    mostra a fila paga atual e confere: nenhum Shopee, nenhum abaixo de R$ 12.
echo     cadastra o Echo Dot 5ª geração (Amazon, R$ 389, 9,5%) DENTRO de uma transação que é
         desfeita no fim, e mostra onde ele cai na fila. O link vem da aba "Amazon" da planilha
         (pin de 13/12); se não achar, use ECHO_LINK=... no ambiente.
simulate lê JSON na entrada: lista de {"busca", "dias", "impressoes", "gasto", "cliques",
         "vendas", "cliques_por_dia", "comissao"} e imprime a recomendação de cada um.
shopee   confirma que a fila orgânica da Shopee segue montando como antes (só leitura).
"""

import json
import os
import sys
from datetime import UTC, datetime
from decimal import Decimal

from app.core.config import get_settings
from app.db.base import Base
from app.db.session import SessionLocal
from app.domain import paid_test
from app.services import paid_test_service as svc

ECHO = dict(marketplace="amazon", title="Echo Dot 5ª geração", category="Dispositivos Amazon",
            reference_price=Decimal("389"), commission_pct=Decimal("9.5"))


def _print_queue(out: dict) -> list[dict]:
    rows = out["candidates"]
    for n, c in enumerate(rows, 1):
        print(f"{n:2d}. {c['marketplace_label']:<14} comissão est. R$ {c['est_commission']:>7} "
              f"({c['commission_pct']}% de R$ {c['reference_price']}) score {c['score']:.3f} "
              f"{'PRIORIDADE ' if c['priority'] else ''}{c['title'][:50]}")
    print(f"\nna fila: {out['total']} | fora: {out['excluded']}")
    if out.get("warning"):
        print("AVISO:", out["warning"])
    return rows


def _check(rows: list[dict]) -> int:
    bad_floor = [c for c in rows if c["est_commission"] < paid_test.PAID_FLOOR]
    bad_mkt = [c for c in rows if c["marketplace"] not in svc.MARKETPLACES]
    print("abaixo de R$ 12,00:", len(bad_floor), "(deve ser 0) | fora de ML/Amazon:",
          len(bad_mkt), "(deve ser 0)")
    return 1 if bad_floor or bad_mkt else 0


def queue(db) -> int:
    return _check(_print_queue(svc.candidates(db, limit=20)))


def _echo_link() -> str | None:
    if os.environ.get("ECHO_LINK"):
        return os.environ["ECHO_LINK"]
    from app.adapters.sheets.registry import get_amazon_sheet

    sheet = get_amazon_sheet(get_settings())
    if sheet is None:
        return None
    for row in sheet.read("A2:K"):
        joined = " ".join(str(c) for c in row).lower()
        if "echo dot" in joined:
            for cell in row:
                cell = str(cell)
                if cell.startswith("http") and ("amazon" in cell or "amzn.to" in cell):
                    return cell.strip()
    return None


def echo(db) -> int:
    link = _echo_link()
    if not link:
        print("não achei o link do Echo Dot na planilha: rode com -e ECHO_LINK=https://...")
        return 2
    print("link usado (exatamente como está na planilha):", link)
    # A tabela nova pode não existir ainda na produção: cria dentro da transação (desfeita).
    try:
        Base.metadata.create_all(bind=db.connection(), checkfirst=True)
        cand = svc.register_candidate(db, affiliate_url=link, **ECHO)
        est = svc.estimate(cand.reference_price, cand.commission_pct)
        print(f"Echo Dot: comissão estimada R$ {est}"
              f" (piso R$ {paid_test.PAID_FLOOR}, prioridade R$ {paid_test.PAID_PRIORITY})")
        rows = _print_queue(svc.candidates(db, limit=20))
        pos = next((n for n, c in enumerate(rows, 1) if c["candidate_id"] == cand.id), None)
        print(f"posição do Echo Dot na fila: {pos}")
        code = _check(rows)
    finally:
        db.rollback()   # nada fica gravado
    print("transação desfeita: nenhum anúncio ativado, nada gravado.")
    return code


def simulate(db) -> int:
    for e in json.load(sys.stdin):
        commission = Decimal(str(e["comissao"]))
        stats = paid_test.Stats(
            days=e.get("dias", 1), impressions=e.get("impressoes", 0), clicks=e.get("cliques", 0),
            spend=Decimal(str(e.get("gasto", 0))), sales=e.get("vendas", 0),
            commission=commission, daily_clicks=tuple(e.get("cliques_por_dia", [])),
            out_of_stock=e.get("esgotou", False), price_increased=e.get("preco_subiu", False))
        r = paid_test.recommend(stats)
        alert = paid_test.spend_alert(stats.spend, stats.sales, commission)
        print(f"{e['busca']}\n   comissão est. {commission} | custo/clique {r.cpc} | "
              f"conversão necessária {r.breakeven_cvr}\n   => {r.label}: {r.reason}"
              + (f"\n   ALERTA: {alert}" if alert else ""))
    return 0


def shopee(db) -> int:
    from app.adapters.marketplace.registry import get_marketplace_adapter
    from app.services import content_service

    adapter = get_marketplace_adapter(get_settings())
    choices, dropped = content_service.choose_for_pin(
        db, adapter, datetime.now(UTC), min_days_between=0, max_price=None)
    print(f"fila orgânica Shopee: {len(choices)} candidatos, {dropped} filtrados "
          "(escolha do Pin do dia segue o código de sempre)")
    return 0 if choices else 1


if __name__ == "__main__":
    with SessionLocal() as session:
        sys.exit({"queue": queue, "echo": echo, "simulate": simulate,
                  "shopee": shopee}[sys.argv[1]](session))
