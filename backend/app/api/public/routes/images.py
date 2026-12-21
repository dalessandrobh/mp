"""Imagem do pin em `/img/{creative_id}.jpg`, pública: quem a busca é o Pinterest.

A URL de origem sai do banco, nunca da requisição, e só vale para criativo de pin: o
endpoint não é um proxy de imagem genérico.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.domain import pin_theme
from app.models.catalog import Product
from app.models.content import Creative
from app.services import content_service, pin_image_service
from app.services._funnel_queries import latest_snapshot

logger = logging.getLogger(__name__)

router = APIRouter(tags=["public"])


def _creative_product(db: Session, creative_id: int) -> Product:
    creative = db.get(Creative, creative_id)
    product = db.get(Product, creative.product_id) if creative else None
    if (
        creative is None
        or creative.format != content_service.FORMAT
        or product is None
        or not product.image_url
    ):
        raise HTTPException(status_code=404, detail="imagem não encontrada")
    return product


@router.get("/img/{creative_id}/preco.jpg", include_in_schema=False)
def pin_image_price(creative_id: int, db: Session = Depends(get_db)) -> Response:
    """Mesma foto com a faixa de preço (preço ATUAL do último snapshot, desconto, benefício)."""
    product = _creative_product(db, creative_id)
    snap = latest_snapshot(db, product.id)
    if snap is None or snap.price is None:
        raise HTTPException(status_code=404, detail="produto sem preço")
    benefit = pin_theme.benefit_phrase(pin_theme.theme_of(product.title))
    try:
        body = pin_image_service.pin_image_with_price(
            product.image_url, str(snap.price),
            str(snap.original_price) if snap.original_price else None, benefit)
    except pin_image_service.ImageUnavailable as exc:
        logger.warning("imagem com preço do criativo %s indisponível: %s", creative_id, exc)
        raise HTTPException(status_code=404, detail="imagem indisponível") from exc
    return Response(content=body, media_type="image/jpeg",
                    headers={"Cache-Control": "public, max-age=3600"})


@router.get("/img/{creative_id}.jpg", include_in_schema=False)
def pin_image(creative_id: int, db: Session = Depends(get_db)) -> Response:
    product = _creative_product(db, creative_id)
    try:
        body = pin_image_service.pin_image(product.image_url)
    except pin_image_service.ImageUnavailable as exc:
        logger.warning("imagem do criativo %s indisponível: %s", creative_id, exc)
        raise HTTPException(status_code=404, detail="imagem indisponível") from exc
    return Response(
        content=body,
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=86400"},
    )
