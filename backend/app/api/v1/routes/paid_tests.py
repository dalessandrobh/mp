"""Esteira de teste paga. Só pessoas: tudo exige o JWT do painel; o MP recomenda, o dono decide."""

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.adapters.marketplace.registry import get_marketplace_adapter
from app.core.config import Settings, get_settings
from app.core.security import require_dashboard_user
from app.db.session import get_db
from app.services import paid_test_service as svc

router = APIRouter(prefix="/paid-tests", tags=["paid-tests"])


class RoundIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    started_on: date
    target_size: int = Field(default=10, ge=1, le=50)
    notes: str | None = None


class ItemsIn(BaseModel):
    product_ids: list[int] = Field(min_length=1, max_length=50)
    started_on: date | None = None


class DailyIn(BaseModel):
    day: date
    impressions: int = Field(ge=0)
    spend: Decimal = Field(ge=0)
    clicks: int = Field(ge=0)
    sales: int = Field(default=0, ge=0)
    real_commission: Decimal | None = Field(default=None, ge=0)


class FlagsIn(BaseModel):
    out_of_stock: bool | None = None
    price_increased: bool | None = None


class DecisionIn(BaseModel):
    decision: str
    reason: str = Field(min_length=1, max_length=500)


@router.get("/candidates")
def candidates(
    limit: int = 20, db: Session = Depends(get_db), settings: Settings = Depends(get_settings),
    _user: str = Depends(require_dashboard_user),
) -> dict:
    return svc.candidates(db, get_marketplace_adapter(settings), limit=min(max(limit, 1), 100))


@router.get("/rounds")
def rounds(db: Session = Depends(get_db), _user: str = Depends(require_dashboard_user)) -> dict:
    return {"rounds": svc.list_rounds(db)}


@router.post("/rounds")
def create_round(body: RoundIn, db: Session = Depends(get_db),
                 _user: str = Depends(require_dashboard_user)) -> dict:
    rnd = svc.create_round(db, name=body.name, started_on=body.started_on,
                           target_size=body.target_size, notes=body.notes)
    db.commit()
    return svc.round_view(db, rnd.id)


@router.get("/rounds/{round_id}")
def round_detail(round_id: int, db: Session = Depends(get_db),
                 _user: str = Depends(require_dashboard_user)) -> dict:
    return svc.round_view(db, round_id)


@router.post("/rounds/{round_id}/items")
def add_items(round_id: int, body: ItemsIn, db: Session = Depends(get_db),
              _user: str = Depends(require_dashboard_user)) -> dict:
    svc.add_items(db, round_id, body.product_ids, started_on=body.started_on)
    db.commit()
    return svc.round_view(db, round_id)


@router.get("/rounds/{round_id}/replacement")
def replacement(round_id: int, db: Session = Depends(get_db),
                settings: Settings = Depends(get_settings),
                _user: str = Depends(require_dashboard_user)) -> dict:
    return svc.replacement(db, get_marketplace_adapter(settings), round_id)


@router.post("/rounds/{round_id}/close")
def close_round(round_id: int, db: Session = Depends(get_db),
                _user: str = Depends(require_dashboard_user)) -> dict:
    svc.close_round(db, round_id)
    db.commit()
    return svc.round_view(db, round_id)


@router.put("/items/{item_id}/daily")
def daily(item_id: int, body: DailyIn, db: Session = Depends(get_db),
          _user: str = Depends(require_dashboard_user)) -> dict:
    svc.upsert_daily(db, item_id, day=body.day, impressions=body.impressions,
                     spend=body.spend, clicks=body.clicks, sales=body.sales,
                     real_commission=body.real_commission)
    db.commit()
    item = svc._get_item(db, item_id)
    return svc.item_view(db, item, svc.today_br())


@router.put("/items/{item_id}/flags")
def flags(item_id: int, body: FlagsIn, db: Session = Depends(get_db),
          _user: str = Depends(require_dashboard_user)) -> dict:
    item = svc.set_flags(db, item_id, out_of_stock=body.out_of_stock,
                         price_increased=body.price_increased)
    db.commit()
    return svc.item_view(db, item, svc.today_br())


@router.post("/items/{item_id}/decision")
def decision(item_id: int, body: DecisionIn, db: Session = Depends(get_db),
             user: str = Depends(require_dashboard_user)) -> dict:
    item = svc.decide(db, item_id, decision=body.decision, reason=body.reason,
                      actor=f"human:{user}")
    db.commit()
    return svc.item_view(db, item, svc.today_br())


@router.get("/learning")
def learning(db: Session = Depends(get_db), _user: str = Depends(require_dashboard_user)) -> dict:
    return {"categories": svc.history(db)}
