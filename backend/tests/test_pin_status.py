from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select

from app.domain import pin_status
from app.models.content import Creative
from app.models.social import PinSheetState, SocialPost
from app.models.tracking import AffiliateLink
from app.services import approval_service, pin_service, pin_status_service
from app.services.pin_sheet_service import HEADER

BASE = "https://mp.test"


class FakeSheet:
    def __init__(self, rows):
        self.rows = rows

    def read(self, cells):
        return [HEADER] if cells == "A1:K1" else self.rows


def _row(link, status, url=""):
    return ["2026-12-15", "t", "d", "b", link, "img", 1, 1, 5, status, url]


def _creatives(db):
    cs = db.execute(select(Creative).where(Creative.format == "organic_post")
                    .order_by(Creative.id)).scalars().all()
    links = {}
    for c in cs:
        links[c.id] = db.execute(select(AffiliateLink).where(
            AffiliateLink.creative_id == c.id, AffiliateLink.channel == "pin")).scalar_one()
    return cs, links


def test_resolve_priority():
    r = pin_status.resolve
    assert r(post_status="PUBLISHED", decision=None, sheet="PENDENTE") == pin_status.PUBLICADO
    assert r(post_status=None, decision="APPROVED", sheet=None) == pin_status.APROVADO
    assert r(post_status=None, decision=None, sheet="ERRO") == pin_status.ERRO
    assert r(post_status=None, decision=None, sheet=None) == pin_status.PENDENTE
    assert pin_status.from_sheet(" Publicado ") == pin_status.PUBLICADO
    assert pin_status.sheet_note(pin_status.PUBLICADO, pin_status.PENDENTE)


def test_sheet_publicado_updates_same_record_and_leaves_waiting(db, ready):
    cs, links = _creatives(db)
    a, b, c = cs[:3]
    rows = [
        _row(f"{BASE}/go/{links[a.id].sub_id}", "Publicado", "https://pin.it/x"),
        _row(f"{BASE}/go/{links[b.id].sub_id}", "Aprovado"),
        _row(f"{BASE}/go/{links[c.id].sub_id}", "Erro"),
        _row("https://outro.site/go/naoexiste", "Pendente"),
    ]
    now = datetime.now(UTC)
    before = approval_service.awaiting_count(db, now=now)
    res = pin_status_service.sync_from_sheet(db, FakeSheet(rows), now=now)
    assert (res.matched, res.published, res.approved, res.unmatched) == (3, 1, 1, 1)

    st = pin_status_service.states(db, [a.id, b.id, c.id])
    assert st[a.id].code == "PUBLICADO" and st[a.id].post_url == "https://pin.it/x"
    assert st[b.id].code == "APROVADO"
    assert st[c.id].code == "ERRO"
    # os três saem de "Aguardando"
    assert approval_service.awaiting_count(db, now=now) == before - 3
    # painel (Pins do dia) enxerga o mesmo registro: postado
    cards = {x.creative_id: x for x in pin_service.recent(db, public_base=BASE, now=now)}
    assert cards[a.id].posted is True
    # idempotente: rodar de novo não duplica nada
    again = pin_status_service.sync_from_sheet(db, FakeSheet(rows), now=now)
    assert again.published == 0 and again.approved == 0
    posts = db.execute(select(SocialPost).where(SocialPost.creative_id == a.id)).scalars().all()
    assert len(posts) == 1


def test_mark_posted_in_panel_wins_over_sheet_pending(db, ready):
    cs, links = _creatives(db)
    a = cs[0]
    pin_service.mark_posted(db, a.id)
    pin_status_service.sync_from_sheet(
        db, FakeSheet([_row(f"{BASE}/go/{links[a.id].sub_id}", "Pendente")]))
    (st,) = pin_status_service.states(db, [a.id]).values()
    assert st.code == "PUBLICADO"
    assert st.note == "a planilha ainda diz Pendente"       # avisa, não edita a planilha
    assert db.get(PinSheetState, a.id).sheet_status == "PENDENTE"


def test_wrong_header_reads_nothing(db, ready):
    class Bad(FakeSheet):
        def read(self, cells):
            return [["x"]] if cells == "A1:K1" else self.rows

    res = pin_status_service.sync_from_sheet(db, Bad([]))
    assert res.error and res.rows == 0
    assert Decimal(0) == 0
