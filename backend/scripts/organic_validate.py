"""Validação das melhorias de clique orgânico. SÓ LEITURA: nada é gravado nem publicado.

Uso (no servidor): $COMPOSE run --rm -T -e PYTHONPATH=/srv backend \
  python scripts/organic_validate.py

1. Fonte de Água para Gatos (venda de 18/12, R$ 38,51, comissão R$ 1,96): deve ficar abaixo do
   piso e fora da fila nova.
2. Um produto de R$ 150+ com nota 4,8+: deve entrar, com título de busca e criativo com preço.
3. A fila nova (top 10): ordem por comissão em R$, prioridade R$ 10+, tema de cada um.
"""

import io
import sys
from datetime import UTC, datetime

from PIL import Image
from sqlalchemy import select

from app.adapters.marketplace.registry import get_marketplace_adapter
from app.core.config import get_settings
from app.db.session import SessionLocal
from app.domain import pin_score, pin_theme
from app.models.catalog import Product
from app.services import content_service, pin_image_service


def main(db) -> int:
    adapter = get_marketplace_adapter(get_settings())
    choices, dropped = content_service.choose_for_pin(
        db, adapter, datetime.now(UTC), min_days_between=0, max_price=None)
    ids = {c.product.id: c for c in choices}
    print(f"fila nova: {len(choices)} produtos; descartados: {dropped}\n")
    status = 0

    fonte = db.execute(select(Product).where(Product.title.ilike("%fonte%gato%"))
                       .order_by(Product.id)).scalars().first()
    if fonte is None:
        print("Fonte de Água para Gatos: não achei no catálogo")
    else:
        snap = content_service._latest_snapshots(db, [fonte.id]).get(fonte.id)
        comm = pin_score.commission_estimate(snap.price, snap.commission_rate) if snap else None
        out = fonte.id not in ids
        print(f"Fonte de Água: preço {snap.price if snap else None}, comissão est. {comm} "
              f"(piso R$ {pin_score.MIN_COMMISSION}) -> "
              f"{'FORA da fila (correto)' if out else 'ENTROU NA FILA (errado)'}")
        status |= 0 if out else 1

    big = next((c for c in choices if c.snapshot.price >= 150
                and c.snapshot.rating is not None and c.snapshot.rating >= 4.8), None)
    if big is None:
        print("\nnenhum produto R$ 150+ nota 4,8+ na fila hoje")
        status |= 1
    else:
        cat = content_service._category_name(db, big.product, adapter.code)
        title = pin_theme.search_title(big.product.title, big.theme, cat)
        benefit = pin_theme.benefit_phrase(big.theme)
        print(f"\nR$ 150+ que entrou: {big.product.title[:70]}\n"
              f"  preço {big.snapshot.price}, nota {big.snapshot.rating}, comissão est. "
              f"{big.commission}, tema {big.theme}, prioridade {big.priority}\n"
              f"  título antes : {content_service._short_title(big.product.title, 100)}\n"
              f"  título depois: {title} ({len(title)} caracteres)\n"
              f"  benefício na faixa: {benefit}")
        try:
            raw = pin_image_service.fetch(big.product.image_url)
            body = pin_image_service.render_with_price(
                raw, price=big.snapshot.price, original_price=big.snapshot.original_price,
                benefit=benefit)
            pct = pin_image_service.discount_pct(big.snapshot.price, big.snapshot.original_price)
            print(f"  criativo com preço: {Image.open(io.BytesIO(body)).size}, "
                  f"{len(body)} bytes, desconto {pct}")
        except pin_image_service.ImageUnavailable as exc:
            print(f"  criativo com preço: foto indisponível agora ({exc})")

    print("\ntop 10 da fila (ordem por comissão em R$, prioridade R$ 10+ primeiro):")
    for n, c in enumerate(choices[:10], 1):
        print(f"{n:2d}. R$ {c.commission:>6} {'PRIORIDADE ' if c.priority else '           '}"
              f"{c.theme:<11} preço {c.snapshot.price:>7} nota {c.snapshot.rating} "
              f"{c.product.title[:45]}")
    return status


if __name__ == "__main__":
    with SessionLocal() as session:
        sys.exit(main(session))
