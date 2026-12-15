"""Validação da esteira de teste paga. SÓ LEITURA: nada é gravado.

Uso (no servidor):
  $COMPOSE run --rm -T backend python scripts/paid_test_validate.py top
  $COMPOSE run --rm -T backend python scripts/paid_test_validate.py simulate < ativos.json

ativos.json: lista de {"busca": "trecho do título", "dias": 4, "impressoes": 900,
  "gasto": 12.5, "cliques": 30, "vendas": 0, "cliques_por_dia": [5, 8, 9, 8]}
A comissão estimada de cada produto vem do último snapshot do catálogo (preço × percentual).
"""

import json
import sys
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select

from app.adapters.marketplace.registry import get_marketplace_adapter
from app.core.config import get_settings
from app.db.session import SessionLocal
from app.domain import paid_test
from app.models.catalog import Product
from app.services import content_service, paid_test_service


def top(db) -> int:
    adapter = get_marketplace_adapter(get_settings())
    out = paid_test_service.candidates(db, adapter, limit=20, now=datetime.now(UTC))
    rows = out["candidates"]
    for n, c in enumerate(rows, 1):
        print(f"{n:2d}. R$ {c['commission']:>6} ({c['commission_pct']}%) "
              f"preço {c['price']:>7} nota {c['rating']} vend {c['sales_volume']} "
              f"score {c['score']:.3f} {'PRIORIDADE ' if c['priority'] else ''}"
              f"{c['title'][:55]}")
    print(f"\ncandidatos que passam: {out['total']}; excluídos: {out['excluded']}")
    low = [c for c in rows if c["commission"] < Decimal("5.00")]
    print("ABAIXO DE R$ 5,00 NO TOP 20:", len(low), "(deve ser 0)")
    return 1 if low else 0


def simulate(db) -> int:
    entries = json.load(sys.stdin)
    for e in entries:
        product = db.execute(select(Product).where(Product.title.ilike(f"%{e['busca']}%"))
                             .order_by(Product.id)).scalars().first()
        if product is None:
            print(f"{e['busca']}: produto não encontrado")
            continue
        snap = content_service._latest_snapshots(db, [product.id]).get(product.id)
        commission = None
        if snap and snap.price is not None and snap.commission_rate is not None:
            commission = (snap.price * snap.commission_rate).quantize(Decimal("0.01"))
        stats = paid_test.Stats(
            days=e.get("dias", 1), impressions=e.get("impressoes", 0), clicks=e.get("cliques", 0),
            spend=Decimal(str(e.get("gasto", 0))), sales=e.get("vendas", 0),
            commission=commission, daily_clicks=tuple(e.get("cliques_por_dia", [])),
            out_of_stock=e.get("esgotou", False), price_increased=e.get("preco_subiu", False))
        r = paid_test.recommend(stats)
        print(f"{product.title[:50]}\n   comissão est. {commission} | custo/clique {r.cpc} | "
              f"conversão necessária {r.breakeven_cvr}\n   => {r.label}: {r.reason}")
    return 0


if __name__ == "__main__":
    with SessionLocal() as session:
        sys.exit({"top": top, "simulate": simulate}[sys.argv[1]](session))
