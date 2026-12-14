from datetime import UTC, datetime

import jwt
import pytest
from fastapi.testclient import TestClient

from app.adapters.sheets.google_sheets import SheetsError
from app.core.config import get_settings
from app.db.session import get_db
from app.domain import amazon_links
from app.domain.amazon_links import InvalidAmazonInput
from app.main import app
from app.services import amazon_pin_service
from app.services.pin_sheet_service import HEADER

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
TAG = "cristianoed05-20"


class FakeSheets:
    def __init__(self, rows=None, header=None, fail=None):
        self.header = list(HEADER) if header is None else header
        self.rows = rows or []
        self.appended = []
        self.fail = fail
        self.service_account_email = "mp@projeto.iam.gserviceaccount.com"

    def read(self, cells):
        if self.fail:
            raise SheetsError(self.fail)
        return [self.header] if cells == "A1:K1" else self.rows

    def append(self, rows):
        self.appended.extend(rows)
        return len(rows)


def test_asin_comes_from_a_bare_asin_or_from_product_links():
    assert amazon_links.parse_asin("b0abc12345") == "B0ABC12345"
    assert amazon_links.parse_asin("https://www.amazon.com.br/dp/B0ABC12345?th=1") == "B0ABC12345"
    long = "https://www.amazon.com.br/Nome-Do-Produto/dp/B0ABC12345/ref=sr_1_1?keywords=x"
    assert amazon_links.parse_asin(long) == "B0ABC12345"
    gp = "https://www.amazon.com.br/gp/product/B0ABC12345"
    assert amazon_links.parse_asin(gp) == "B0ABC12345"
    with pytest.raises(InvalidAmazonInput):
        amazon_links.parse_asin("123")


def test_the_link_is_the_plain_amazon_link_with_the_associate_tag():
    assert amazon_links.affiliate_url("B0ABC12345", TAG) == (
        "https://www.amazon.com.br/dp/B0ABC12345?tag=cristianoed05-20"
    )
    with pytest.raises(InvalidAmazonInput):
        amazon_links.affiliate_url("B0ABC12345", "")


def test_lines_become_entries_and_bad_lines_are_reported_not_dropped_silently():
    text = (
        "# comentário\n"
        "B0ABC12345 | Organizador de gavetas | Casa e Organização | Cabe em qualquer gaveta\n"
        "B0ABC12346 | Sem quadro\n"
        "123 | ASIN ruim\n"
        "B0ABC12347\n"
        "B0ABC12345 | Repetido\n"
    )
    entries, problems = amazon_pin_service.parse_lines(text)

    assert [e.asin for e in entries] == ["B0ABC12345", "B0ABC12346"]
    assert entries[0].board == "Casa e Organização" and entries[1].board == "Achadinhos"
    assert len(problems) == 3
    assert any("ASIN inválido" in p for p in problems)
    assert any("falta o título" in p for p in problems)
    assert any("repetido" in p for p in problems)


def test_the_row_has_the_agreed_columns_no_price_and_the_amazon_disclosure():
    result = amazon_pin_service.prepare(
        "B0ABC12345 | Organizador de gavetas | Casa | Cabe em qualquer gaveta", tag=TAG, now=NOW
    )
    row = result.rows[0]

    assert len(row) == len(HEADER) == 11
    assert row[0] == "2026-12-14" and row[1] == "Organizador de gavetas" and row[3] == "Casa"
    assert row[4] == "https://www.amazon.com.br/dp/B0ABC12345?tag=cristianoed05-20"
    assert "Como Associado da Amazon, eu ganho com compras qualificadas" in row[2]
    assert "R$" not in row[2]
    assert row[5] == "" and row[6:9] == ["", "", ""]
    assert row[9] == "Pendente" and row[10] == ""


def test_delivery_appends_and_skips_links_posted_in_the_last_30_days():
    sheet = FakeSheets(rows=[
        ["2026-12-01", "x", "x", "x",
         "https://www.amazon.com.br/dp/B0ABC12345?tag=cristianoed05-20"],
        ["2026-10-01", "x", "x", "x", "https://www.amazon.com.br/dp/B0ABC12346?tag=cristianoed05-20"],
    ])
    text = "B0ABC12345 | Repetido recente\nB0ABC12346 | Antigo, pode voltar\nB0ABC12347 | Novo"
    result = amazon_pin_service.deliver(sheet, text, tag=TAG, now=NOW)

    assert result.written == 2 and result.duplicates == 1
    assert [r[1] for r in sheet.appended] == ["Antigo, pode voltar", "Novo"]


def test_a_wrong_header_writes_nothing():
    sheet = FakeSheets(header=["Data", "Outra coisa"])
    result = amazon_pin_service.deliver(sheet, "B0ABC12345 | Título", tag=TAG, now=NOW)

    assert sheet.appended == [] and "cabeçalho" in result.error


def test_a_sheet_error_is_reported_and_nothing_is_written():
    sheet = FakeSheets(fail="sem permissão na planilha")
    result = amazon_pin_service.deliver(sheet, "B0ABC12345 | Título", tag=TAG, now=NOW)

    assert result.error == "sem permissão na planilha" and sheet.appended == []


@pytest.fixture
def client(db):
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: get_settings().model_copy(
        update={"amazon_partner_tag": TAG}
    )
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def _auth():
    token = jwt.encode({"email": "dono@example.com"}, get_settings().jwt_secret, algorithm="HS256")
    return {"Authorization": f"Bearer {token}"}


def test_endpoint_needs_a_logged_in_person(client):
    assert client.post("/api/v1/amazon/pins", json={"text": "B0ABC12345 | T"}).status_code in (
        401, 403,
    )


def test_endpoint_previews_without_touching_the_sheet(client, monkeypatch):
    def boom(settings):
        raise AssertionError("pré-visualizar não pode abrir a planilha")

    monkeypatch.setattr("app.api.v1.routes.amazon.get_amazon_sheet", boom)
    response = client.post(
        "/api/v1/amazon/pins", json={"text": "B0ABC12345 | Título | Casa"}, headers=_auth()
    )

    body = response.json()
    assert response.status_code == 200 and body["written"] == 0
    assert body["preview"][0]["link"].endswith("B0ABC12345?tag=cristianoed05-20")


def test_endpoint_writes_when_asked(client, monkeypatch):
    sheet = FakeSheets()
    monkeypatch.setattr("app.api.v1.routes.amazon.get_amazon_sheet", lambda settings: sheet)
    response = client.post(
        "/api/v1/amazon/pins", json={"text": "B0ABC12345 | Título", "write": True},
        headers=_auth(),
    )

    assert response.status_code == 200 and response.json()["written"] == 1
    assert len(sheet.appended) == 1


def test_endpoint_without_a_partner_tag_is_refused(db):
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: get_settings().model_copy(
        update={"amazon_partner_tag": ""}
    )
    try:
        response = TestClient(app).post(
            "/api/v1/amazon/pins", json={"text": "B0ABC12345 | T"}, headers=_auth()
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 400 and "AMAZON_PARTNER_TAG" in response.text
