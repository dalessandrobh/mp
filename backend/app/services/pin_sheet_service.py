"""Entrega do "Pin do dia" numa planilha do Google Sheets, uma linha por pin.

Só muda a SAÍDA do pacote: a seleção dos produtos, os textos e os links são os mesmos que
iam para o WhatsApp. A planilha é o ponto de entrega para a automação que publica depois.

Regras que não se negociam aqui:

* **Só anexa.** Nunca edita nem apaga linha existente, e o cabeçalho não é tocado. Se o
  cabeçalho da planilha não for o esperado, nada é escrito (escrever na aba errada seria
  pior do que não escrever).
* **Link orgânico = link de afiliado final.** A coluna E leva o link do canal `pin` já
  encurtado pelo marketplace (s.shopee.com.br / meli.la / link.amazon), com o código MP como
  sub_id. Nunca o domínio do MP (o Pinterest o bloqueou como destino), nunca o link limpo do
  produto, nunca o de anúncio (`pinads`). Linha que não passa nisso NÃO é gravada como
  Pendente: vira erro no log e no resumo.
* **Sem duplicar.** Já existe linha com a mesma Data e o mesmo Link orgânico, ou com o mesmo
  Título e a mesma Imagem em qualquer data (exceto a que deu Erro)? O pin é pulado e o motivo
  vai para o log. O mesmo produto não entra duas vezes na fila.
* **Falha não derruba o pacote.** Os pins já estão no banco e aparecem em "Pins do dia" no
  painel; se a planilha falhar, o erro é registrado e devolvido, e nada na planilha muda.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import urlparse

from app.adapters.sheets.google_sheets import GoogleSheets, SheetsError
from app.services.content_service import TZ

logger = logging.getLogger(__name__)

HEADER = [
    "Data", "Título", "Descrição", "Board", "Link orgânico", "Link da imagem",
    "Preço", "Vendidos", "Nota", "Status", "Link do pin publicado",
]
STATUS_PENDING = "Pendente"
ADS_MARK = "pinads"
# Únicos destinos aceitos na coluna E.
ALLOWED_HOSTS = ("s.shopee.com.br", "meli.la", "link.amazon")


@dataclass
class SheetResult:
    written: int = 0
    duplicates: int = 0
    rejected: list[str] = field(default_factory=list)
    error: str | None = None
    warnings: list[str] = field(default_factory=list)


def _number(value, kind):
    if value in (None, ""):
        return ""
    return kind(value)


def affiliate_link_error(link: str | None) -> str | None:
    """Motivo de o link não servir como destino do pin, ou None se está certo."""
    link = (link or "").strip()
    if not link:
        return "sem link de afiliado"
    if ADS_MARK in link:
        return "o link orgânico não pode ser o de anúncio (pinads)"
    parsed = urlparse(link)
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in ALLOWED_HOSTS:
        return (
            "o link orgânico tem de ser o de afiliado final (s.shopee.com.br, meli.la ou "
            f"link.amazon), não {parsed.hostname or link!r}"
        )
    if not parsed.path.strip("/"):
        return "o link de afiliado está sem código"
    return None


def row_for(package: dict, day: str) -> list:
    """Uma linha da planilha, nas colunas A..K, a partir de um pin do pacote."""
    link = (package.get("affiliate_url") or "").strip()
    error = affiliate_link_error(link)
    if error:
        raise ValueError(error)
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
        # Mesmo produto = mesmo título + mesma imagem, em qualquer data. Linha que deu Erro
        # não conta: o pin pode ser refeito.
        seen_products = {
            (_normal(r[1]), str(r[5]).strip())
            for r in sheets.read("A2:J")
            if len(r) >= 6 and _normal(r[9] if len(r) > 9 else "") != "erro"
        }
        rows: list[list] = []
        titles: list[tuple[str, str]] = []
        for package in packages:
            try:
                row = row_for(package, day)
            except ValueError as exc:
                # Não grava como Pendente: erro no log e no resumo; os demais seguem.
                msg = f"pin {package.get('creative_id')}: {exc}"
                result.rejected.append(msg)
                logger.error("pins_sheet_row_rejected %s", msg)
                continue
            if (day, row[4]) in existing:
                result.duplicates += 1
                logger.info("pins_sheet_skip_duplicate date=%s link=%s", day, row[4])
                continue
            product_key = (_normal(row[1]), str(row[5]).strip())
            if product_key in seen_products:
                result.duplicates += 1
                logger.info("pins_sheet_skip_duplicate_product title=%r", row[1])
                continue
            seen_products.add(product_key)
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
