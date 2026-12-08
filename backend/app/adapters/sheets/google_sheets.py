"""Google Sheets (API v4) com conta de serviço: só o que a planilha "Pins do dia" precisa.

Três operações — ler cabeçalho, ler as colunas usadas na checagem de duplicidade e anexar
linhas no fim. Nada aqui edita ou apaga célula existente: `append` só acrescenta, e é o único
método que escreve. Os valores vão como RAW: texto continua texto (a data não vira serial e
um texto começando com "=" nunca é avaliado como fórmula).
"""

import json
import logging
from typing import Any
from urllib.parse import quote

from google.auth.transport.requests import AuthorizedSession
from google.oauth2 import service_account

logger = logging.getLogger(__name__)

SCOPE = "https://www.googleapis.com/auth/spreadsheets"
API = "https://sheets.googleapis.com/v4/spreadsheets"
TIMEOUT = 30


class SheetsError(Exception):
    """Falha ao falar com a planilha (credencial, permissão, rede ou formato)."""


def credentials_info(*, json_text: str, file_path: str) -> dict:
    """JSON da conta de serviço, da variável ou do arquivo. Nunca fixo no código."""
    raw = json_text.strip()
    if not raw and file_path:
        try:
            with open(file_path, encoding="utf-8") as handle:
                raw = handle.read()
        except OSError as exc:
            raise SheetsError(f"não consegui ler o arquivo de credencial: {exc}") from exc
    if not raw:
        raise SheetsError("sem credencial: defina GOOGLE_SERVICE_ACCOUNT_JSON ou _FILE")
    try:
        info = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SheetsError("a credencial não é um JSON válido") from exc
    if info.get("type") != "service_account" or not info.get("client_email"):
        raise SheetsError("a credencial não é de uma conta de serviço")
    return info


class GoogleSheets:
    def __init__(self, *, spreadsheet_id: str, tab: str, info: dict) -> None:
        self._id = spreadsheet_id
        self._tab = tab
        self.service_account_email: str = info["client_email"]
        try:
            credentials = service_account.Credentials.from_service_account_info(
                info, scopes=[SCOPE]
            )
        except (ValueError, KeyError) as exc:
            raise SheetsError(f"credencial inválida: {exc}") from exc
        self._session = AuthorizedSession(credentials)

    def _range(self, cells: str) -> str:
        return quote(f"'{self._tab}'!{cells}", safe="")

    def _request(self, method: str, url: str, **kwargs: Any) -> dict:
        try:
            response = self._session.request(method, url, timeout=TIMEOUT, **kwargs)
        except Exception as exc:  # rede, DNS, refresh do token
            raise SheetsError(f"falha de rede/autenticação: {exc}") from exc
        if response.status_code == 403:
            raise SheetsError(
                f"sem permissão na planilha: compartilhe-a como Editor com "
                f"{self.service_account_email}"
            )
        if response.status_code == 404:
            raise SheetsError("planilha ou aba não encontrada (confira o ID e o nome da aba)")
        if not response.ok:
            raise SheetsError(f"Sheets respondeu {response.status_code}: {response.text[:200]}")
        return response.json()

    def read(self, cells: str) -> list[list[str]]:
        body = self._request("GET", f"{API}/{self._id}/values/{self._range(cells)}")
        return body.get("values", [])

    def append(self, rows: list[list[Any]]) -> int:
        """Anexa ao final da tabela. Devolve quantas linhas o Sheets confirmou."""
        body = self._request(
            "POST",
            f"{API}/{self._id}/values/{self._range('A:K')}:append"
            "?valueInputOption=RAW&insertDataOption=INSERT_ROWS",
            json={"majorDimension": "ROWS", "values": rows},
        )
        return int(body.get("updates", {}).get("updatedRows", 0))
