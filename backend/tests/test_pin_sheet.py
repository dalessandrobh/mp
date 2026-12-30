"""Entrega do Pin do dia na planilha: só anexa, não duplica e desliga o WhatsApp."""

import json
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.adapters.sheets import registry
from app.adapters.sheets.google_sheets import SheetsError, credentials_info
from app.core.config import get_settings
from app.db.session import get_db
from app.main import app
from app.services import pin_sheet_service
from app.services.pin_sheet_service import HEADER
from tests.test_content import testing_products  # noqa: F401  (usada via usefixtures)

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
DAY = "2026-12-07"


def _pin(n=1, **extra):
    return {
        "title": f"Título {n}", "description": f"Descrição {n}\n\n#publi", "board": "Casa",
        "tracked_url": f"https://mp.test/go/shpc0000p0000{n}cr0120261207pin",
        "affiliate_url": f"https://s.shopee.com.br/code{n}",
        "image_url": f"https://cf.shopee.com.br/file/{n}", "price": 14.9,
        "sales_volume": 1521, "rating": 4.9, **extra,
    }


class FakeSheets:
    def __init__(self, header=None, rows=None, fail=None):
        self.header = list(HEADER) if header is None else header
        self.rows = rows or []
        self.appended = []
        self.fail = fail
        self.service_account_email = "mp@projeto.iam.gserviceaccount.com"

    def read(self, cells):
        if self.fail:
            raise SheetsError(self.fail)
        if cells == "A1:K1":
            return [self.header]
        return self.rows

    def append(self, rows):
        if self.fail:
            raise SheetsError(self.fail)
        self.appended.extend(rows)
        return len(rows)


def test_each_pin_becomes_one_row_in_the_agreed_column_order():
    sheet = FakeSheets()
    result = pin_sheet_service.deliver(sheet, [_pin(1), _pin(2)], now=NOW)

    assert result.written == 2 and result.error is None
    assert sheet.appended[0] == [
        DAY, "Título 1", "Descrição 1\n\n#publi", "Casa",
        "https://s.shopee.com.br/code1",
        "https://cf.shopee.com.br/file/1", 14.9, 1521, 4.9, "Pendente", "",
    ]
    assert len(sheet.appended[1]) == 11


def test_missing_numbers_are_left_blank_and_the_date_uses_sao_paulo_time():
    sheet = FakeSheets()
    late_utc = datetime(2026, 12, 8, 1, 30, tzinfo=UTC)  # ainda 07/12 em São Paulo
    pin_sheet_service.deliver(
        sheet, [_pin(price=None, sales_volume=None, rating=None, board=None)], now=late_utc
    )
    row = sheet.appended[0]
    assert row[0] == "2026-12-07"
    assert row[3] == "" and row[6] == row[7] == row[8] == ""


def test_same_date_and_organic_link_is_skipped_and_other_rows_still_go():
    existing = [[DAY, "x", "x", "x", _pin(1)["affiliate_url"]]]
    sheet = FakeSheets(rows=existing)
    result = pin_sheet_service.deliver(sheet, [_pin(1), _pin(2)], now=NOW)

    assert (result.written, result.duplicates) == (1, 1)
    assert len(sheet.appended) == 1 and sheet.appended[0][1] == "Título 2"


def test_the_same_link_on_another_day_is_not_a_duplicate():
    sheet = FakeSheets(rows=[["2026-12-06", "x", "x", "x", _pin(1)["affiliate_url"]]])
    assert pin_sheet_service.deliver(sheet, [_pin(1)], now=NOW).written == 1


def test_repeated_link_inside_one_batch_is_written_once():
    sheet = FakeSheets()
    result = pin_sheet_service.deliver(sheet, [_pin(1), _pin(1)], now=NOW)
    assert (result.written, result.duplicates) == (1, 1)


def test_the_paid_ad_link_is_never_written():
    sheet = FakeSheets()
    bad = _pin(1, affiliate_url="https://s.shopee.com.br/x-pinads")
    result = pin_sheet_service.deliver(sheet, [bad], now=NOW)
    assert sheet.appended == [] and "pinads" in result.rejected[0]


def test_unexpected_header_writes_nothing():
    sheet = FakeSheets(header=["Data", "Outra coisa"])
    result = pin_sheet_service.deliver(sheet, [_pin()], now=NOW)
    assert sheet.appended == [] and result.written == 0
    assert "cabeçalho" in result.error


def test_sheet_errors_are_reported_and_nothing_is_written():
    sheet = FakeSheets(fail="sem permissão na planilha")
    result = pin_sheet_service.deliver(sheet, [_pin()], now=NOW)
    assert result.error == "sem permissão na planilha" and sheet.appended == []


def test_no_packages_means_no_calls():
    sheet = FakeSheets(fail="não devia ser chamada")
    assert pin_sheet_service.deliver(sheet, [], now=NOW).error is None


def _settings(**update):
    return get_settings().model_copy(update=update)


def test_sheet_is_off_when_nothing_is_configured():
    assert registry.get_pin_sheet(_settings()) is None


def test_half_configured_sheet_fails_loudly():
    with pytest.raises(SheetsError, match="pela metade"):
        registry.get_pin_sheet(_settings(google_sheets_spreadsheet_id="abc"))


def test_credentials_must_be_a_service_account_json(tmp_path):
    with pytest.raises(SheetsError, match="JSON"):
        credentials_info(json_text="isto não é json", file_path="")
    with pytest.raises(SheetsError, match="conta de serviço"):
        credentials_info(json_text=json.dumps({"type": "authorized_user"}), file_path="")
    path = tmp_path / "sa.json"
    path.write_text(json.dumps({"type": "service_account", "client_email": "a@b.c"}))
    assert credentials_info(json_text="", file_path=str(path))["client_email"] == "a@b.c"


@pytest.fixture
def client(db):
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: _settings(public_base_url="https://mp.test")
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_settings, None)


def _generate(client, key):
    headers = {"X-API-Key": get_settings().n8n_api_key, "Idempotency-Key": key}
    return client.post("/api/v1/trigger/content/generate?dry_run=false", headers=headers).json()


@pytest.mark.usefixtures("testing_products")
def test_with_a_sheet_the_package_goes_to_it_and_not_to_whatsapp(client, set_autonomy, monkeypatch):
    set_autonomy(3)
    sheet = FakeSheets()
    monkeypatch.setattr("app.api.v1.routes.triggers.get_pin_sheet", lambda settings: sheet)

    body = _generate(client, "s-1")

    assert body["items"] == []  # o n8n só manda WhatsApp para o que vem em items
    assert body["summary"]["created"] == 2
    assert body["summary"]["sheet"] == {"written": 2, "duplicates": 0, "rejected": []}
    assert len(sheet.appended) == 2
    assert all(
        row[4].startswith("https://s.shopee.com.br/") and row[9] == "Pendente"
        for row in sheet.appended
    )


@pytest.mark.usefixtures("testing_products")
def test_a_sheet_failure_is_reported_but_the_pins_still_exist(client, set_autonomy, monkeypatch):
    set_autonomy(3)
    monkeypatch.setattr(
        "app.api.v1.routes.triggers.get_pin_sheet",
        lambda settings: FakeSheets(fail="sem permissão na planilha"),
    )
    body = _generate(client, "s-2")

    assert body["summary"]["created"] == 2
    assert body["summary"]["sheet_error"] == "sem permissão na planilha"
    assert any("planilha Pins do dia" in w for w in body["warnings"])
    assert body["items"] == []


@pytest.mark.usefixtures("testing_products")
def test_without_a_sheet_the_old_delivery_is_unchanged(client, set_autonomy):
    set_autonomy(3)
    body = _generate(client, "s-3")
    assert len(body["items"]) == 2 and "sheet" not in body["summary"]


@pytest.mark.parametrize("bad", [
    "https://mp.dsearch.com.br/go/shpc0000p00001cr0120261207pin",
    "https://shopee.com.br/produto-i.1.2",
    "https://www.amazon.com.br/dp/B01",
    "http://s.shopee.com.br/abc",
    "https://s.shopee.com.br/",
    "",
])
def test_only_the_final_affiliate_domains_are_written(bad):
    sheet = FakeSheets()
    good = _pin(2)
    result = pin_sheet_service.deliver(
        sheet, [_pin(1, affiliate_url=bad), good], now=NOW)
    # A recusada não vira Pendente; a boa segue.
    assert result.written == 1 and len(result.rejected) == 1 and result.error is None
    assert [r[4] for r in sheet.appended] == [good["affiliate_url"]]


@pytest.mark.parametrize("ok", [
    "https://s.shopee.com.br/abc123", "https://meli.la/2xYz", "https://link.amazon/B01Shdjsq",
])
def test_each_marketplace_final_link_is_accepted(ok):
    sheet = FakeSheets()
    assert pin_sheet_service.deliver(
        sheet, [_pin(1, affiliate_url=ok)], now=NOW).written == 1


class _Response:
    def __init__(self, status=200, body=None):
        self.status_code, self._body, self.text = status, body or {}, str(body)

    @property
    def ok(self):
        return self.status_code < 400

    def json(self):
        return self._body


def _client_with(monkeypatch, responses):
    from app.adapters.sheets import google_sheets

    calls = []

    class FakeSession:
        def __init__(self, credentials):
            pass

        def request(self, method, url, **kwargs):
            calls.append((method, url, kwargs))
            return responses.pop(0)

    monkeypatch.setattr(
        google_sheets.service_account.Credentials, "from_service_account_info",
        classmethod(lambda cls, info, scopes: object()),
    )
    monkeypatch.setattr(google_sheets, "AuthorizedSession", FakeSession)
    info = {"type": "service_account", "client_email": "mp@p.iam.gserviceaccount.com"}
    return google_sheets.GoogleSheets(spreadsheet_id="SID", tab="Página1", info=info), calls


def test_append_goes_to_the_end_of_the_tab_as_raw_values(monkeypatch):
    sheets, calls = _client_with(monkeypatch, [_Response(body={"updates": {"updatedRows": 2}})])

    assert sheets.append([["a"], ["b"]]) == 2
    method, url, kwargs = calls[0]
    assert method == "POST"
    assert "/SID/values/%27P%C3%A1gina1%27%21A%3AK:append" in url
    assert "valueInputOption=RAW" in url and "insertDataOption=INSERT_ROWS" in url
    assert kwargs["json"]["values"] == [["a"], ["b"]]


def test_permission_error_names_the_service_account_to_share_with(monkeypatch):
    sheets, _ = _client_with(monkeypatch, [_Response(status=403)])
    with pytest.raises(SheetsError, match="mp@p.iam.gserviceaccount.com"):
        sheets.read("A1:K1")


def test_missing_sheet_or_tab_is_a_clear_error(monkeypatch):
    sheets, _ = _client_with(monkeypatch, [_Response(status=404)])
    with pytest.raises(SheetsError, match="não encontrada"):
        sheets.read("A1:K1")


def test_image_column_uses_the_mp_hosted_2x3_image_when_available():
    sheet = FakeSheets()
    pin = _pin(1, pin_image_url="https://mp.test/img/7.jpg")
    pin_sheet_service.deliver(sheet, [pin], now=NOW)

    assert sheet.appended[0][5] == "https://mp.test/img/7.jpg"


def test_image_column_falls_back_to_the_product_image():
    sheet = FakeSheets()
    pin_sheet_service.deliver(sheet, [_pin(1)], now=NOW)

    assert sheet.appended[0][5] == "https://cf.shopee.com.br/file/1"


@pytest.mark.usefixtures("testing_products")
def test_generated_package_carries_the_marketplace_link_not_the_mp_domain(db):
    from decimal import Decimal

    from app.adapters.marketplace.mock.adapter import MockAdapter
    from app.services import content_service

    result = content_service.generate_daily_package(
        db, MockAdapter(), None, count=2, max_sub_id_length=48,
        llm_cap_usd=Decimal("1.00"), public_base="https://mp.test",
    )
    assert result.packages
    for p in result.packages:
        assert "/go/" in p["tracked_url"]  # interno
        assert p["affiliate_url"] != p["tracked_url"]
        assert "mp.test" not in p["affiliate_url"]
        assert "mp.test" not in p["caption"].split("PIN ORGÂNICO")[1].split("\n\n")[0]


def test_same_title_and_image_on_another_day_is_the_same_product_and_is_skipped():
    old = ["2026-12-01", "Título 1", "d", "Casa", "https://s.shopee.com.br/old",
           "https://cf.shopee.com.br/file/1", 14.9, 10, 4.9, "Pendente", ""]
    sheet = FakeSheets(rows=[old])
    result = pin_sheet_service.deliver(sheet, [_pin(1), _pin(2)], now=NOW)
    assert result.written == 1 and result.duplicates == 1
    assert sheet.appended[0][1] == "Título 2"


def test_a_row_marked_erro_does_not_block_the_same_product():
    old = ["2026-12-01", "Título 1", "d", "Casa", "https://s.shopee.com.br/old",
           "https://cf.shopee.com.br/file/1", 14.9, 10, 4.9, "Erro", ""]
    sheet = FakeSheets(rows=[old])
    result = pin_sheet_service.deliver(sheet, [_pin(1)], now=NOW)
    assert result.written == 1 and result.duplicates == 0


def test_same_product_twice_in_one_batch_is_written_once():
    sheet = FakeSheets()
    result = pin_sheet_service.deliver(
        sheet, [_pin(1), _pin(1, affiliate_url="https://s.shopee.com.br/other")], now=NOW)
    assert result.written == 1 and result.duplicates == 1
