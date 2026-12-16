from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.domain.autonomy import MIN_LEVEL, ActionClass

router = APIRouter(tags=["health"])


@router.get("/health")
def health(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Estado da app + em que trilhos ela está rodando.

    Os flags de modo aparecem aqui de propósito: em produção é a forma mais
    rápida de confirmar que a plataforma não está tocando sistema externo.
    """
    try:
        db.execute(text("SELECT 1"))
        database = "up"
    except Exception:
        database = "down"

    # Fonte ÚNICA do nível de autonomia: o ambiente (AI_AUTONOMY_LEVEL). Uma linha antiga no
    # banco não é lida pelo código; aparece aqui só para a tela poder avisar a divergência.
    stale = None
    if database == "up":
        try:
            stale = db.execute(text(
                "SELECT value::text FROM config_parameters WHERE key = 'AI_AUTONOMY_LEVEL'"
            )).scalar_one_or_none()
        except Exception:
            db.rollback()
    required = {
        "criar_campanha": MIN_LEVEL[ActionClass.CREATE_CAMPAIGN],
        "publicar_pin_pela_api": MIN_LEVEL[ActionClass.PUBLISH_ORGANIC],
        "mudar_portfolio_sozinho": MIN_LEVEL[ActionClass.PORTFOLIO_CHANGE],
    }

    return {
        "status": "ok" if database == "up" else "degraded",
        "environment": settings.app_env,
        "database": database,
        "mode": {
            "mock_marketplace": settings.mock_marketplace,
            "mock_ads": settings.mock_ads,
            "dry_run": settings.dry_run,
            "ai_autonomy_level": settings.ai_autonomy_level,
            "autonomy_source": "variável AI_AUTONOMY_LEVEL do servidor (.env)",
            "autonomy_required": required,
            "autonomy_db_ignored": str(stale).strip('"') if stale is not None else None,
            "llm_enabled": settings.opportunity_use_llm,
        },
    }
