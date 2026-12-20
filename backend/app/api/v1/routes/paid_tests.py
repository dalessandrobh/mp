"""Esteira de teste paga. Só pessoas: tudo exige o JWT do painel; o MP recomenda, o dono decide."""

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.security import require_dashboard_user
from app.db.session import get_db
from app.services import paid_test_service as svc

router = APIRouter(prefix="/paid-tests", tags=["paid-tests"])


class RoundIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    started_on: date
    target_size: int = Field(default=10, ge=1, le=50)
    notes: str | None = None


class CandidateIn(BaseModel):
    marketplace: str
    title: str = Field(min_length=1, max_length=300)
    category: str | None = Field(default=None, max_length=120)
    reference_price: Decimal = Field(gt=0)
    affiliate_url: str = Field(min_length=8, max_length=1000)
    commission_pct: Decimal | None = Field(default=None, gt=0, le=100)
    image_url: str | None = None
    original_price: Decimal | None = Field(default=None, gt=0)
    rating: Decimal | None = Field(default=None, ge=0, le=5)
    rating_count: int | None = Field(default=None, ge=0)


class ItemsIn(BaseModel):
    candidate_ids: list[int] = Field(min_length=1, max_length=50)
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
    limit: int = 20, db: Session = Depends(get_db),
    _user: str = Depends(require_dashboard_user),
) -> dict:
    return svc.candidates(db, limit=min(max(limit, 1), 100))


@router.post("/candidates")
def register_candidate(body: CandidateIn, db: Session = Depends(get_db),
                       _user: str = Depends(require_dashboard_user)) -> dict:
    cand = svc.register_candidate(db, **body.model_dump())
    db.commit()
    return svc._cand_row(cand, None)


@router.get("/commission-reference")
def commission_reference(_user: str = Depends(require_dashboard_user)) -> dict:
    return {"marketplaces": {
        m: [{"words": list(w), "pct": p} for w, p in rows]
        for m, rows in svc.COMMISSION_REFERENCE.items()},
        "note": "percentuais de referência para selecionar; a comissão exibida é estimativa"}


@router.get("/finance")
def finance(days: int = 14, db: Session = Depends(get_db),
            _user: str = Depends(require_dashboard_user)) -> dict:
    return {"items": svc.finance(db, days=days)}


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
    svc.add_items(db, round_id, body.candidate_ids, started_on=body.started_on)
    db.commit()
    return svc.round_view(db, round_id)


@router.get("/rounds/{round_id}/replacement")
def replacement(round_id: int, db: Session = Depends(get_db),
                _user: str = Depends(require_dashboard_user)) -> dict:
    return svc.replacement(db, round_id)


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
