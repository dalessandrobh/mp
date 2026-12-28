"""Importação do relatório da Shopee (cliques, pedidos, comissão), entregue a cada 3 dias.

Leiaute do CSV (cabeçalho obrigatório, `,` ou `;` como separador, qualquer ordem de colunas):

    data,sub_id,cliques,pedidos,comissao
    2026-12-27,shpc0000p0001c2cre520261226pin,12,1,3.45
    2026-12-27,,310,2,5.95

* `data`: AAAA-MM-DD ou DD/MM/AAAA.
* `sub_id`: o código do link, quando o relatório da Shopee o traz; vazio = linha agregada do dia.
* `cliques`, `pedidos`: inteiros. `comissao`: reais, com `.` ou `,` decimal.
* Reimportar o mesmo dia e o mesmo sub_id SUBSTITUI a linha: a Muse pode reenviar o período sem
  somar em dobro.

Linha ruim não derruba as boas: vai para `errors` com o número da linha, e nada dela é gravado.
Com `dry_run` nada é gravado, só se mostra o que entraria.
"""

import csv
import io
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import DomainError
from app.domain import sub_id as sub_id_format
from app.models.tracking import ShopeeReportRow

MAX_ROWS = 20000
REQUIRED = ("data", "cliques", "pedidos", "comissao")
ALIASES = {
    "data": "data", "date": "data", "dia": "data",
    "sub_id": "sub_id", "subid": "sub_id", "sub id": "sub_id", "sub_id1": "sub_id",
    "cliques": "cliques", "clicks": "cliques", "clique": "cliques",
    "pedidos": "pedidos", "orders": "pedidos", "pedido": "pedidos",
    "comissao": "comissao", "commission": "comissao", "comissão": "comissao",
}


@dataclass
class ImportResult:
    dry_run: bool
    rows: int = 0
    inserted: int = 0
    updated: int = 0
    errors: list[str] = field(default_factory=list)
    first_day: date | None = None
    last_day: date | None = None
    clicks: int = 0
    orders: int = 0
    commission: Decimal = Decimal(0)
    unattributed_rows: int = 0


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).strip().lower()


def _day(value: str) -> date:
    value = value.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return date.fromisoformat(value)
    m = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", value)
    if m:
        return date(int(m[3]), int(m[2]), int(m[1]))
    raise ValueError(f"data inválida: {value!r} (use AAAA-MM-DD ou DD/MM/AAAA)")


def _int(value: str, name: str) -> int:
    value = (value or "").strip().replace(".", "").replace(" ", "")
    if value == "":
        return 0
    if not re.fullmatch(r"\d+", value):
        raise ValueError(f"{name} inválido: {value!r}")
    return int(value)


def _money(value: str) -> Decimal:
    value = (value or "").strip().replace("R$", "").replace(" ", "")
    if value == "":
        return Decimal(0)
    if "," in value:  # 1.234,56
        value = value.replace(".", "").replace(",", ".")
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"comissão inválida: {value!r}") from exc
    if number < 0:
        raise ValueError("comissão negativa")
    return number.quantize(Decimal("0.01"))


def _reader(text: str):
    text = text.lstrip("\ufeff")
    first = text.splitlines()[0] if text.strip() else ""
    delimiter = ";" if first.count(";") > first.count(",") else ","
    return csv.reader(io.StringIO(text), delimiter=delimiter)


def parse(text: str) -> tuple[list[dict], list[str]]:
    """CSV -> linhas válidas e erros. Duas linhas do mesmo dia e sub_id viram uma só (soma)."""
    reader = _reader(text)
    try:
        header = next(reader)
    except StopIteration:
        raise DomainError("o CSV está vazio") from None
    columns = [ALIASES.get(_plain(c)) for c in header]
    missing = [c for c in REQUIRED if c not in columns]
    if missing:
        raise DomainError(
            f"cabeçalho sem as colunas: {', '.join(missing)}. "
            "Esperado: data,sub_id,cliques,pedidos,comissao"
        )
    merged: dict[tuple[date, str], dict] = {}
    errors: list[str] = []
    for number, raw in enumerate(reader, start=2):
        if not any(cell.strip() for cell in raw):
            continue
        if number - 1 > MAX_ROWS:
            raise DomainError(f"CSV grande demais (mais de {MAX_ROWS} linhas)")
        cells = {name: (raw[i] if i < len(raw) else "") for i, name in enumerate(columns) if name}
        try:
            day = _day(cells["data"])
            sub = (cells.get("sub_id") or "").strip()
            row = {"day": day, "sub_id": sub, "clicks": _int(cells["cliques"], "cliques"),
                   "orders": _int(cells["pedidos"], "pedidos"),
                   "commission": _money(cells["comissao"])}
        except ValueError as exc:
            errors.append(f"linha {number}: {exc}")
            continue
        key = (day, sub)
        if key in merged:
            for k in ("clicks", "orders", "commission"):
                merged[key][k] += row[k]
        else:
            merged[key] = row
    return list(merged.values()), errors


def _derive(sub: str) -> tuple[str | None, int | None]:
    if not sub:
        return None, None
    try:
        parts = sub_id_format.parse(sub)
    except DomainError:
        return None, None
    return parts.channel, parts.product_id


def import_csv(db: Session, text: str, *, dry_run: bool = False,
               now: datetime | None = None) -> ImportResult:
    rows, errors = parse(text)
    result = ImportResult(dry_run=dry_run, rows=len(rows), errors=errors)
    now = now or datetime.now(UTC)
    for row in rows:
        channel, product_id = _derive(row["sub_id"])
        if channel is None:
            result.unattributed_rows += 1
        result.clicks += row["clicks"]
        result.orders += row["orders"]
        result.commission += row["commission"]
        day = row["day"]
        result.first_day = day if result.first_day is None else min(result.first_day, day)
        result.last_day = day if result.last_day is None else max(result.last_day, day)
        existing = db.execute(select(ShopeeReportRow).where(
            ShopeeReportRow.day == day, ShopeeReportRow.sub_id == row["sub_id"]
        )).scalar_one_or_none()
        if existing is None:
            result.inserted += 1
        else:
            result.updated += 1
        if dry_run:
            continue
        if existing is None:
            existing = ShopeeReportRow(day=day, sub_id=row["sub_id"])
            db.add(existing)
        existing.channel, existing.product_id = channel, product_id
        existing.clicks, existing.orders = row["clicks"], row["orders"]
        existing.commission, existing.imported_at = row["commission"], now
    if not dry_run:
        db.flush()
    return result
