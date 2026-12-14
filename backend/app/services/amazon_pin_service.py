"""Fase 1 da Amazon: de uma lista de ASINs para linhas na aba "Amazon" da planilha.

Sem API (a Creators API exige 10 vendas qualificadas em 30 dias): a pessoa escolhe os produtos e
dá o título; o MP monta o link com a tag de associado, o texto com a divulgação da Amazon e grava
uma linha por pin, com Status "Pendente". Não busca nada na Amazon, então nada de preço, nota,
vendidos nem imagem: preço em texto estático não é permitido, e a imagem a pessoa anexa ao pin.

Uma linha de entrada: `ASIN ou link | título | quadro | frase (opcional)`.
Mesmas colunas e mesmas regras da aba da Shopee: só anexa, cabeçalho intocado, sem duplicar.
"""

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from app.adapters.sheets.google_sheets import GoogleSheets, SheetsError
from app.domain import amazon_links
from app.domain.amazon_links import InvalidAmazonInput
from app.services.content_service import TZ
from app.services.pin_sheet_service import HEADER, STATUS_PENDING, _normal

logger = logging.getLogger(__name__)

TITLE_MAX = 100
DESCRIPTION_MAX = 800
DEFAULT_BOARD = "Achadinhos"
NO_REPEAT_DAYS = 30


@dataclass
class Entry:
    asin: str
    title: str
    board: str
    blurb: str


@dataclass
class AmazonResult:
    rows: list[list] = field(default_factory=list)
    written: int = 0
    duplicates: int = 0
    errors: list[str] = field(default_factory=list)   # linhas de entrada recusadas
    error: str | None = None                          # falha da planilha


def parse_lines(text: str) -> tuple[list[Entry], list[str]]:
    entries: list[Entry] = []
    problems: list[str] = []
    seen: set[str] = set()
    for number, raw in enumerate((text or "").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")]
        try:
            asin = amazon_links.parse_asin(parts[0])
        except InvalidAmazonInput as exc:
            problems.append(f"linha {number}: {exc}")
            continue
        title = parts[1] if len(parts) > 1 else ""
        if not title:
            problems.append(f"linha {number}: falta o título (ASIN | título | quadro | frase)")
            continue
        if len(title) > TITLE_MAX:
            problems.append(
                f"linha {number}: título com {len(title)} caracteres (máximo {TITLE_MAX})"
            )
            continue
        if asin in seen:
            problems.append(f"linha {number}: ASIN {asin} repetido na lista")
            continue
        seen.add(asin)
        entries.append(Entry(
            asin=asin, title=title,
            board=(parts[2] if len(parts) > 2 and parts[2] else DEFAULT_BOARD),
            blurb=(parts[3] if len(parts) > 3 else ""),
        ))
    return entries, problems


def description(entry: Entry) -> str:
    body = entry.blurb or entry.title
    text = f"{body}\n\n{amazon_links.DISCLOSURE}\n#achadinhos"
    if len(text) > DESCRIPTION_MAX:
        raise InvalidAmazonInput(f"{entry.asin}: descrição passa de {DESCRIPTION_MAX} caracteres")
    return text


def row_for(entry: Entry, *, tag: str, day: str) -> list:
    return [
        day, entry.title, description(entry), entry.board,
        amazon_links.affiliate_url(entry.asin, tag),
        "",  # imagem: a pessoa anexa ao criar o pin (a Amazon limita o uso das imagens dela)
        "", "", "",  # preço, vendidos, nota: não temos API; preço em texto estático não vale
        STATUS_PENDING, "",
    ]


def _recent_links(rows: list[list], today: date) -> set[str]:
    cutoff = today - timedelta(days=NO_REPEAT_DAYS)
    links: set[str] = set()
    for r in rows:
        if len(r) < 5:
            continue
        try:
            when = date.fromisoformat(str(r[0]).strip())
        except ValueError:
            continue
        if when >= cutoff:
            links.add(str(r[4]).strip())
    return links


def prepare(text: str, *, tag: str, now: datetime) -> AmazonResult:
    """Só monta as linhas (pré-visualização): não toca na planilha."""
    result = AmazonResult()
    entries, result.errors = parse_lines(text)
    day = now.astimezone(TZ).date().isoformat()
    for entry in entries:
        try:
            result.rows.append(row_for(entry, tag=tag, day=day))
        except InvalidAmazonInput as exc:
            result.errors.append(str(exc))
    return result


def deliver(sheets: GoogleSheets, text: str, *, tag: str, now: datetime) -> AmazonResult:
    result = prepare(text, tag=tag, now=now)
    if not result.rows:
        return result
    today = now.astimezone(TZ).date()
    try:
        header = sheets.read("A1:K1")
        found = header[0] if header else []
        if [_normal(c) for c in found] != [_normal(c) for c in HEADER]:
            raise SheetsError(
                "o cabeçalho da aba da Amazon não é o esperado, então não escrevi nada. "
                f"Esperado: {HEADER}. Encontrado: {found}"
            )
        recent = _recent_links(sheets.read("A2:E"), today)
        fresh: list[list] = []
        for row in result.rows:
            if row[4] in recent:
                result.duplicates += 1
                logger.info("amazon_sheet_skip_duplicate link=%s", row[4])
                continue
            recent.add(row[4])
            fresh.append(row)
        if fresh:
            result.written = sheets.append(fresh)
            for row in fresh:
                logger.info(
                    "amazon_sheet_row_written date=%s title=%r link=%s", row[0], row[1], row[4]
                )
    except SheetsError as exc:
        result.error = str(exc)
        logger.error("amazon_sheet_error: %s", exc)
    return result
