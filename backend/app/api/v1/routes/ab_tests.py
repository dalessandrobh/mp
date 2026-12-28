"""Teste produto direto × hub. Só pessoas: exige o JWT do painel."""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.marketplace.registry import get_marketplace_adapter
from app.adapters.sheets.google_sheets import SheetsError
from app.adapters.sheets.registry import get_test_sheet
from app.core.config import Settings, get_settings
from app.core.security import require_dashboard_user
from app.db.session import get_db
from app.models.hub import AbTest
from app.services import ab_service, hub_service

router = APIRouter(prefix="/ab-tests", tags=["ab-tests"])


class StartIn(BaseModel):
    name: str = Field(default="Direto × hub no Instagram", max_length=120)
    family: str = "ig"
    min_days: int = Field(default=7, ge=3, le=60)


@router.get("")
def list_tests(_user=Depends(require_dashboard_user), db: Session = Depends(get_db)):
    tests = db.execute(select(AbTest).order_by(AbTest.id.desc()).limit(20)).scalars().all()
    return {"items": [ab_service.report(db, t) for t in tests]}


@router.post("")
def start(body: StartIn, _user=Depends(require_dashboard_user), db: Session = Depends(get_db)):
    test = ab_service.start_test(db, name=body.name, family=body.family, min_days=body.min_days)
    return ab_service.report(db, test)


@router.post("/{test_id}/close")
def close(test_id: int, _user=Depends(require_dashboard_user), db: Session = Depends(get_db)):
    return ab_service.report(db, ab_service.close_test(db, test_id))


@router.post("/{test_id}/run-today")
def run_today(test_id: int, _user=Depends(require_dashboard_user), db: Session = Depends(get_db),
              settings: Settings = Depends(get_settings)):
    """O par de hoje + a aba "Teste IG" + a vitrine do hub (o mesmo que roda às 06:00)."""
    test = ab_service.get_test(db, test_id)
    adapter = get_marketplace_adapter(settings)
    rows, notes = ab_service.assign_day(
        db, adapter, test, max_sub_id_length=settings.subid_max_length,
        max_price=settings.content_max_price)
    sheet_info: dict = {}
    try:
        sheet = get_test_sheet(settings)
    except SheetsError as exc:
        sheet, sheet_info["error"] = None, str(exc)
    if sheet is not None and rows:
        outcome = ab_service.deliver(db, sheet, rows)
        sheet_info = {"written": outcome.written, "duplicates": outcome.duplicates,
                      **({"error": outcome.error} if outcome.error else {})}
    elif sheet is None and "error" not in sheet_info:
        sheet_info["error"] = "planilha não configurada"
    hub = hub_service.refresh(db, adapter, max_sub_id_length=settings.subid_max_length,
                              max_price=settings.content_max_price)
    return {"notes": notes, "sheet": sheet_info, "hub_selected": hub.selected,
            "report": ab_service.report(db, test)}
