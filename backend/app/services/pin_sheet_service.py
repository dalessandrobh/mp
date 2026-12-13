"""Entrega do "Pin do dia" numa planilha do Google Sheets, uma linha por pin.

Só muda a SAÍDA do pacote: a seleção dos produtos, os textos e os links são os mesmos que
iam para o WhatsApp. A planilha é o ponto de entrega para a automação que publica depois.

Regras que não se negociam aqui:

* **Só anexa.** Nunca edita nem apaga linha existente, e o cabeçalho não é tocado. Se o
  cabeçalho da planilha não for o esperado, nada é escrito (escrever na aba errada seria
  pior do que não escrever).
* **Link orgânico, nunca o de anúncio.** A coluna E leva o link do canal `pin`; um link
  `pinads` é recusado.
* **Sem duplicar.** Já existe linha com a mesma Data e o mesmo Link orgânico? O pin é
  pulado e o motivo vai para o log.
* **Falha não derruba o pacote.** Os pins já estão no banco e aparecem em "Pins do dia" no
  painel; se a planilha falhar, o erro é registrado e devolvido, e nada na planilha muda.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime

from app.adapters.sheets.google_sheets import GoogleSheets, SheetsError
from app.services.content_service import TZ

logger = logging.getLogger(__name__)

HEADER = [
    "Data", "Título", "Descrição", "Board", "Link orgânico", "Link da imagem",
    "Preço", "Vendidos", "Nota", "Status", "Link do pin publicado",
]
STATUS_PENDING = "Pendente"
ADS_MARK = "pinads"


@dataclass
class SheetResult:
    written: int = 0
    duplicates: int = 0
    error: str | None = None
    warnings: list[str] = field(default_factory=list)


def _number(value, kind):
    if value in (None, ""):
        return ""
    return kind(value)


def row_for(package: dict, day: str) -> list:
    """Uma linha da planilha, nas colunas A..K, a partir de um pin do pacote."""
    link = package["tracked_url"]
    if ADS_MARK in link:
        raise ValueError("o link orgânico não pode ser o de anúncio (pinads)")
    if "/go/" not in link:
        raise ValueError(
            "o link orgânico tem de ser o /go/ do MP (confira PUBLIC_BASE_URL), não o link cru"
        )
    return [
        day,
        package["title"],
        package["description"],
        package.get("board") or "",
        link,
        # A imagem 2:3 que o MP serve (/img/<id>.jpg), pronta para o Pinterest; sem
        # PUBLIC_BASE_URL cai na imagem original do produto.
        package.get("pin_image_url") or package.get("image_url") or "",
        _number(package.get("price"), float),
        _number(package.get("sales_volume"), int),
        _number(package.get("rating"), float),
        STATUS_PENDING,
        "",  # preenchido depois pela automação que publica
    ]


def _normal(text: str) -> str:
    return " ".join(str(text).split()).casefold()


def deliver(sheets: GoogleSheets, packages: list[dict], *, now: datetime) -> SheetResult:
    result = SheetResult()
    if not packages:
        return result
    day = now.astimezone(TZ).date().isoformat()
    try:
        header = sheets.read("A1:K1")
        found = header[0] if header else []
        if [_normal(c) for c in found] != [_normal(c) for c in HEADER]:
            raise SheetsError(
                "o cabeçalho da planilha não é o esperado, então não escrevi nada. "
                f"Esperado: {HEADER}. Encontrado: {found}"
            )
        existing = {
            (str(r[0]).strip(), str(r[4]).strip())
            for r in sheets.read("A2:E")
            if len(r) >= 5
        }
        rows: list[list] = []
        titles: list[tuple[str, str]] = []
        for package in packages:
            row = row_for(package, day)
            if (day, row[4]) in existing:
                result.duplicates += 1
                logger.info("pins_sheet_skip_duplicate date=%s link=%s", day, row[4])
                continue
            existing.add((day, row[4]))
            rows.append(row)
            titles.append((row[1], row[4]))
        if rows:
            result.written = sheets.append(rows)
            for title, link in titles:
                logger.info("pins_sheet_row_written date=%s title=%r link=%s", day, title, link)
    except (SheetsError, ValueError) as exc:
        result.error = str(exc)
        logger.error("pins_sheet_error: %s", exc)
    return result
