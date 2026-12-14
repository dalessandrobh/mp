"""Pins da Amazon (Fase 1, sem API). Só pessoas: exige o JWT do painel."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.adapters.sheets.google_sheets import SheetsError
from app.adapters.sheets.registry import get_amazon_sheet
from app.core.config import Settings, get_settings
from app.core.exceptions import DomainError
from app.core.security import require_dashboard_user
from app.services import amazon_pin_service

router = APIRouter(prefix="/amazon", tags=["amazon"])


class AmazonPinsIn(BaseModel):
    text: str = Field(max_length=20000)
    write: bool = False  # False = só pré-visualiza


@router.post("/pins")
def amazon_pins(
    body: AmazonPinsIn,
    settings: Settings = Depends(get_settings),
    _user: str = Depends(require_dashboard_user),
) -> dict:
    if not settings.amazon_partner_tag:
        raise DomainError("AMAZON_PARTNER_TAG não configurada (ex.: seunome-20)")
    now = datetime.now(UTC)
    if not body.write:
        result = amazon_pin_service.prepare(body.text, tag=settings.amazon_partner_tag, now=now)
    else:
        try:
            sheet = get_amazon_sheet(settings)
        except SheetsError as exc:
            raise DomainError(str(exc)) from exc
        if sheet is None:
            raise DomainError(
                "planilha não configurada (GOOGLE_SHEETS_SPREADSHEET_ID e credencial)"
            )
        result = amazon_pin_service.deliver(
            sheet, body.text, tag=settings.amazon_partner_tag, now=now
        )
    return {
        "written": result.written, "duplicates": result.duplicates, "errors": result.errors,
        "sheet_error": result.error,
        "preview": [
            {"title": r[1], "description": r[2], "board": r[3], "link": r[4]} for r in result.rows
        ],
    }
