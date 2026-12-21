"""Pins do dia no painel. Só pessoas: exige o JWT do painel."""

from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.exceptions import DomainError
from app.core.security import require_dashboard_user
from app.db.session import get_db
from app.services import (
    commission_calibration,
    pin_measurement_service,
    pin_service,
    pin_status_service,
)

router = APIRouter(prefix="/pins", tags=["pins"])


@router.get("/today")
def pins_today(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _user: str = Depends(require_dashboard_user),
) -> dict:
    if not settings.public_base:
        raise DomainError("PUBLIC_BASE_URL não configurada: sem ela o pin não tem link nem imagem")
    pin_status_service.maybe_sync(db, settings)
    cards = pin_service.recent(db, public_base=settings.public_base,
                               price_banner=settings.pin_price_banner)
    unified = pin_status_service.states(db, [c.creative_id for c in cards])
    return {
        "items": [
            {
                "creative_id": c.creative_id, "product_id": c.product_id, "title": c.title,
                "board": c.board, "description": c.description, "link": c.link,
                "image_url": c.image_url, "pin_it_url": c.pin_it_url, "posted": c.posted,
                "created_at": c.created_at.isoformat(),
                "commission": c.commission, "theme": c.theme, "price": c.price,
                "title_before": c.title_before, "image_original_url": c.image_original_url,
                "image_price_url": c.image_price_url,
                "unified_status": unified[c.creative_id].code,
                "unified_label": unified[c.creative_id].label,
                "post_url": unified[c.creative_id].post_url,
                "sheet_note": unified[c.creative_id].note,
            }
            for c in cards
        ],
        "price_banner_enabled": settings.pin_price_banner,
        "calibration": _calibration(db),
        "pending": sum(1 for c in cards if not c.posted),
        "pending_commission_sum": str(sum(
            (Decimal(c.commission) for c in cards if not c.posted and c.commission), Decimal(0)
        )),
    }


class MeasurementIn(BaseModel):
    outbound_clicks: int | None = Field(default=None, ge=0)
    sales: int | None = Field(default=None, ge=0)
    real_commission: Decimal | None = Field(default=None, ge=0)


def _calibration(db: Session) -> dict:
    c = commission_calibration.current(db)
    return {"factor": str(c.factor), "source": c.source, "orders": c.orders,
            "matched_orders": c.matched_orders, "provisional": c.provisional,
            "cap": str(c.cap) if c.cap is not None else None,
            "observed_rate": str(c.observed_rate.quantize(Decimal("0.0001")))
            if c.observed_rate is not None else None,
            "catalog_median_rate": str(c.catalog_median_rate.quantize(Decimal("0.0001")))
            if c.catalog_median_rate is not None else None}


@router.get("/calibration")
def calibration(db: Session = Depends(get_db),
                _user: str = Depends(require_dashboard_user)) -> dict:
    return _calibration(db)


@router.get("/measurement")
def measurement(by: str = "theme", db: Session = Depends(get_db),
                _user: str = Depends(require_dashboard_user)) -> dict:
    """Cliques de saída, vendas e EPC por tema ou por produto. Sem importação = sem dado."""
    return {"by": by, "items": pin_measurement_service.summary(db, by)}


@router.put("/{creative_id}/measurement")
def import_measurement(creative_id: int, body: MeasurementIn, db: Session = Depends(get_db),
                       _user: str = Depends(require_dashboard_user)) -> dict:
    row = pin_measurement_service.import_numbers(
        db, creative_id, outbound_clicks=body.outbound_clicks, sales=body.sales,
        real_commission=body.real_commission)
    return {"creative_id": creative_id, "outbound_clicks": row.outbound_clicks,
            "sales": row.sales, "real_commission": row.real_commission}


@router.post("/sync-sheet")
def sync_sheet(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _user: str = Depends(require_dashboard_user),
) -> dict:
    """Lê a planilha agora. O MP só lê: nenhuma linha dela é editada."""
    result = pin_status_service.maybe_sync(db, settings, force=True)
    if result is None:
        raise DomainError("planilha não configurada ou indisponível")
    return {"rows": result.rows, "matched": result.matched, "approved": result.approved,
            "published": result.published, "unmatched": result.unmatched,
            "warnings": result.warnings, "error": result.error}


@router.post("/{creative_id}/posted")
def mark_posted(
    creative_id: int,
    db: Session = Depends(get_db),
    _user: str = Depends(require_dashboard_user),
) -> dict:
    try:
        created = pin_service.mark_posted(db, creative_id)
    except pin_service.PinError as exc:
        raise DomainError(str(exc)) from exc
    return {"creative_id": creative_id, "marked": created}
