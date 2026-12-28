"""KPI semanal e importação do relatório da Shopee. Só pessoas: exige o JWT do painel."""

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.security import require_dashboard_user
from app.db.session import get_db
from app.domain import channels
from app.services import kpi_service, shopee_report_service

router = APIRouter(prefix="/kpi", tags=["kpi"])


class ReportIn(BaseModel):
    csv: str = Field(min_length=1, max_length=2_000_000)
    dry_run: bool = False


@router.get("/weekly")
def get_weekly(weeks: int = Query(default=8, ge=1, le=26),
               _user=Depends(require_dashboard_user), db: Session = Depends(get_db)):
    return kpi_service.weekly(db, weeks=weeks)


@router.post("/shopee-report")
def import_shopee_report(body: ReportIn, _user=Depends(require_dashboard_user),
                         db: Session = Depends(get_db)):
    result = shopee_report_service.import_csv(db, body.csv, dry_run=body.dry_run)
    return {
        "dry_run": result.dry_run, "rows": result.rows, "inserted": result.inserted,
        "updated": result.updated, "errors": result.errors, "clicks": result.clicks,
        "orders": result.orders, "commission": str(result.commission),
        "unattributed_rows": result.unattributed_rows,
        "first_day": result.first_day.isoformat() if result.first_day else None,
        "last_day": result.last_day.isoformat() if result.last_day else None,
    }


@router.get("/channels")
def list_channels(_user=Depends(require_dashboard_user)):
    return {"channels": [
        {"code": c.code, "label": c.label, "organic": c.organic,
         "measured_by_mp": channels.measured_by_mp(c.code)}
        for c in channels.CHANNELS.values()]}
