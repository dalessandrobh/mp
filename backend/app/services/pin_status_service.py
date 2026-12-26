"""Status único do pin e leitura da planilha (o MP só LÊ, nunca edita linha dela).

O estado vive em três lugares que já existiam: `social_posts` (o pin saiu), `publish_approvals`
(a decisão de uma pessoa) e a planilha (preenchida pela automação que publica). Aqui eles viram
UM status por pin (`domain/pin_status.py`), usado por Publicação, Pins do dia e a planilha.

"Marcar como postado" (painel) e "Publicado" na planilha gravam o MESMO registro
(`social_posts`), então o pin sai de "Aguardando/Falta postar" por qualquer um dos dois caminhos.
"""

import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.sheets.google_sheets import GoogleSheets, SheetsError
from app.domain import pin_status
from app.models.social import PinSheetState, SocialPost
from app.models.tracking import AffiliateLink
from app.services import approval_service
from app.services.pin_sheet_service import HEADER, _normal
from app.services.publishing_constants import CHANNEL, STATUS_PUBLISHED

logger = logging.getLogger(__name__)
SHEET_ACTOR = "human:planilha"
_THROTTLE_SECONDS = 60
_last_sync = 0.0


@dataclass(frozen=True)
class PinState:
    code: str
    label: str
    post_url: str | None
    sheet_status: str | None
    note: str | None


@dataclass
class SyncResult:
    rows: int = 0
    matched: int = 0
    approved: int = 0
    published: int = 0
    unmatched: int = 0
    warnings: list[str] = field(default_factory=list)
    error: str | None = None


def states(db: Session, creative_ids: list[int], *, channel: str = CHANNEL) -> dict[int, PinState]:
    if not creative_ids:
        return {}
    posts = {
        cid: (status, url)
        for cid, status, url in db.execute(
            select(SocialPost.creative_id, SocialPost.status, SocialPost.post_url).where(
                SocialPost.channel == channel, SocialPost.creative_id.in_(creative_ids))
        ).all()
    }
    decisions = approval_service.latest_decisions(db, channel=channel, creative_ids=creative_ids)
    mirror = {
        m.creative_id: m
        for m in db.execute(
            select(PinSheetState).where(PinSheetState.creative_id.in_(creative_ids))
        ).scalars()
    }
    out: dict[int, PinState] = {}
    for cid in creative_ids:
        post_status, post_url = posts.get(cid, (None, None))
        m = mirror.get(cid)
        sheet = m.sheet_status if m else None
        code = pin_status.resolve(post_status=post_status, decision=decisions.get(cid),
                                  sheet=sheet)
        out[cid] = PinState(
            code=code, label=pin_status.LABEL[code],
            post_url=post_url or (m.post_url if m else None), sheet_status=sheet,
            note=pin_status.sheet_note(code, sheet),
        )
    return out


def _creative_for_link(db: Session, link: str) -> int | None:
    """Link da coluna E -> criativo do canal `pin`.

    Linha nova traz o link de afiliado final (casa com `short_url`); linha antiga traz
    `.../go/<sub_id>` (casa pelo sub_id). Qualquer outra coisa não casa.
    """
    if "/go/" in link:
        sub_id = link.rsplit("/go/", 1)[1].split("?")[0].strip("/ ")
        cond = AffiliateLink.sub_id == sub_id
    else:
        cond = AffiliateLink.short_url == link
    return db.execute(
        select(AffiliateLink.creative_id).where(
            cond, AffiliateLink.channel == CHANNEL, AffiliateLink.revoked_at.is_(None)
        ).limit(1)
    ).scalar_one_or_none()


def sync_from_sheet(
    db: Session, sheets: GoogleSheets, *, now: datetime | None = None
) -> SyncResult:
    now = now or datetime.now(UTC)
    result = SyncResult()
    try:
        header = sheets.read("A1:K1")
        found = header[0] if header else []
        if [_normal(c) for c in found] != [_normal(c) for c in HEADER]:
            raise SheetsError("o cabeçalho da planilha não é o esperado; não li nada")
        rows = sheets.read("A2:K")
    except SheetsError as exc:
        result.error = str(exc)
        logger.error("pin_sheet_sync_error: %s", exc)
        return result

    for offset, row in enumerate(rows):
        if len(row) < 5 or not str(row[4]).strip():
            continue
        result.rows += 1
        creative_id = _creative_for_link(db, str(row[4]).strip())
        if creative_id is None:
            result.unmatched += 1
            continue
        result.matched += 1
        status = pin_status.from_sheet(row[9] if len(row) > 9 else None)
        url = str(row[10]).strip() if len(row) > 10 and str(row[10]).strip() else None
        if status is None:
            result.warnings.append(f"linha {offset + 2}: status desconhecido na planilha")
            continue
        mirror = db.get(PinSheetState, creative_id)
        if mirror is None:
            mirror = PinSheetState(creative_id=creative_id, row_number=offset + 2,
                                   sheet_status=status, post_url=url, synced_at=now)
            db.add(mirror)
        else:
            mirror.row_number, mirror.sheet_status = offset + 2, status
            mirror.post_url, mirror.synced_at = url, now

        if status == pin_status.APROVADO:
            current = approval_service.latest_decisions(
                db, channel=CHANNEL, creative_ids=[creative_id]).get(creative_id)
            if current != "APPROVED":
                r = approval_service.decide(db, creative_ids=[creative_id],
                                            decision="APPROVED", actor=SHEET_ACTOR, now=now)
                result.approved += r.recorded
        elif status == pin_status.PUBLICADO:
            if not url:
                result.warnings.append(f"linha {offset + 2}: Publicado sem link do pin")
            exists = db.execute(select(SocialPost.id).where(
                SocialPost.creative_id == creative_id, SocialPost.channel == CHANNEL)
            ).first()
            if exists is None:
                link = db.execute(select(AffiliateLink).where(
                    AffiliateLink.creative_id == creative_id,
                    AffiliateLink.channel == CHANNEL,
                    AffiliateLink.revoked_at.is_(None))).scalar_one()
                db.add(SocialPost(
                    product_id=link.product_id, creative_id=creative_id,
                    affiliate_link_id=link.id, channel=CHANNEL, status=STATUS_PUBLISHED,
                    post_url=url, published_at=now,
                    payload={"manual": True, "source": "planilha", "row": offset + 2}))
                result.published += 1
    db.flush()
    return result


def maybe_sync(db: Session, settings, *, force: bool = False) -> SyncResult | None:
    """Leitura best-effort ao abrir as telas: no máximo 1 por minuto, e nunca derruba a tela."""
    global _last_sync
    if not force and time.monotonic() - _last_sync < _THROTTLE_SECONDS:
        return None
    from app.adapters.sheets.registry import get_pin_sheet
    try:
        sheets = get_pin_sheet(settings)
        if sheets is None:
            return None
        _last_sync = time.monotonic()
        return sync_from_sheet(db, sheets)
    except Exception:  # noqa: BLE001 - a planilha fora do ar não pode quebrar o painel
        logger.exception("pin_sheet_sync_failed")
        return None

