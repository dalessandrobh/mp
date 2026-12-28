"""Hub de achadinhos: gestão das ofertas e medição. Só pessoas: exige o JWT do painel."""

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.marketplace.registry import get_marketplace_adapter
from app.core.config import Settings, get_settings
from app.core.security import require_dashboard_user
from app.db.session import get_db
from app.models.hub import HubOffer
from app.services import hub_service as svc

router = APIRouter(prefix="/hub", tags=["hub"])


class OfferIn(BaseModel):
    marketplace: str
    title: str = Field(min_length=1, max_length=200)
    category: str | None = Field(default=None, max_length=80)
    price: Decimal = Field(gt=0)
    affiliate_url: str = Field(min_length=8, max_length=1000)
    original_price: Decimal | None = Field(default=None, gt=0)
    rating: Decimal | None = Field(default=None, ge=0, le=5)
    image_url: str | None = Field(default=None, max_length=1000)
    commission_pct: Decimal | None = Field(default=None, gt=0, le=100)
    expires_on: date | None = None


class CheckIn(BaseModel):
    price: Decimal | None = Field(default=None, gt=0)
    rating: Decimal | None = Field(default=None, ge=0, le=5)
    in_stock: bool = True


class ReleaseIn(BaseModel):
    price: Decimal | None = Field(default=None, gt=0)
    rating: Decimal | None = Field(default=None, ge=0, le=5)


@router.get("/offers")
def list_offers(status: str | None = Query(default=None), _user=Depends(require_dashboard_user),
                db: Session = Depends(get_db)):
    query = select(HubOffer).order_by(HubOffer.id.desc()).limit(300)
    if status:
        query = query.where(HubOffer.status == status.upper())
    return {"items": [svc.offer_dict(o) for o in db.execute(query).scalars()]}


@router.post("/offers")
def register_offer(body: OfferIn, _user=Depends(require_dashboard_user),
                   db: Session = Depends(get_db)):
    return svc.offer_dict(svc.register_manual(db, **body.model_dump()))


@router.post("/offers/{offer_id}/check")
def check_offer(offer_id: int, body: CheckIn, _user=Depends(require_dashboard_user),
                db: Session = Depends(get_db)):
    return svc.offer_dict(svc.check_offer(db, offer_id, **body.model_dump()))


@router.post("/offers/{offer_id}/release")
def release_offer(offer_id: int, body: ReleaseIn, _user=Depends(require_dashboard_user),
                  db: Session = Depends(get_db)):
    return svc.offer_dict(svc.release(db, offer_id, **body.model_dump()))


@router.post("/offers/{offer_id}/remove")
def remove_offer(offer_id: int, _user=Depends(require_dashboard_user),
                 db: Session = Depends(get_db)):
    return svc.offer_dict(svc.remove(db, offer_id))


@router.get("/stats")
def get_stats(days: int = Query(default=14, ge=1, le=90), _user=Depends(require_dashboard_user),
              db: Session = Depends(get_db)):
    return svc.stats(db, days=days)


@router.post("/refresh")
def refresh_now(_user=Depends(require_dashboard_user), db: Session = Depends(get_db),
                settings: Settings = Depends(get_settings)):
    """Atualiza a vitrine Shopee agora (o mesmo que roda todo dia no pacote das 06:00)."""
    result = svc.refresh(db, get_marketplace_adapter(settings),
                         max_sub_id_length=settings.subid_max_length,
                         max_price=settings.content_max_price)
    return result.__dict__
