"""Formato do sub_id: a chave que liga uma venda ao produto, campanha e criativo.

    {mp}c{campanha}p{produto}cr{criativo}{yyyymmdd}{canal}
    ex.: shpc00bpp000e6hcr0720260906meta

SOMENTE letras e dígitos. Medido na API real da Shopee (Fase 9): hífen e underline são
recusados com `11001 invalid sub id`; maiúsculas, minúsculas e dígitos passam; o limite de
tamanho fica entre 49 e 55 caracteres (48 foi aceito, 56 não). O formato anterior, com hífens
(`shp-c00bp-...`), nunca poderia ter chegado à Shopee.

Sem separador, a leitura depende de LARGURA FIXA, e por isso o único segmento variável — o
canal — vai por último: mp (3) · c+campanha (1+4) · p+produto (1+6) ·
cr+criativo (2+2; acima de 1295, cx+3) · data (8) · canal. Ids internos em base36
minúsculo com zeros à esquerda.
Id 0 significa "ainda não existe" (ex.: link gerado antes da campanha); ids reais começam em 1.

Funções puras. O tamanho máximo é parâmetro de quem chama (UNKNOWN-4): estourar levanta erro,
nunca trunca.
"""

import re
from dataclasses import dataclass
from datetime import date

from app.core.exceptions import DomainError

_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyz"
_CHANNEL = re.compile(r"^[a-z0-9]+$")
_PREFIX = re.compile(r"^[a-z0-9]{3}$")
_PATTERN = re.compile(
    r"^(?P<mp>[a-z0-9]{3})c(?P<campaign>[0-9a-z]{4})p(?P<product>[0-9a-z]{6})"
    r"(?:cr(?P<creative>[0-9a-z]{2})|cx(?P<creative_wide>[0-9a-z]{3}))"
    r"(?P<date>\d{8})(?P<channel>[a-z0-9]+)$"
)
# O id do criativo cabe em 2 dígitos base36 (até 1295) com o marcador `cr`. Acima disso passa
# para 3 dígitos com o marcador `cx` (até 46655). Os sub_ids antigos não mudam: continuam
# `cr` + 2, então links e pedidos já emitidos seguem sendo lidos.
_NARROW_MAX = 36**2 - 1
_WIDE_MAX = 36**3 - 1


class InvalidSubId(DomainError):
    status_code = 422
    code = "INVALID_SUB_ID"


@dataclass(frozen=True)
class SubIdParts:
    marketplace: str
    campaign_id: int | None
    product_id: int
    creative_id: int | None
    channel: str
    day: date


def to_base36(value: int, width: int) -> str:
    if value < 0:
        raise InvalidSubId("id negativo não cabe no sub_id", details={"value": value})
    digits = ""
    while value:
        value, rem = divmod(value, 36)
        digits = _ALPHABET[rem] + digits
    return (digits or "0").rjust(width, "0")


def creative_marker(creative_id: int) -> str:
    """O trecho do criativo no sub_id: `cr`+2 dígitos, ou `cx`+3 acima de 1295."""
    if creative_id > _WIDE_MAX:
        raise InvalidSubId(
            "id do criativo não cabe no sub_id", details={"creative_id": creative_id}
        )
    if creative_id <= _NARROW_MAX:
        return f"cr{to_base36(creative_id, 2)}"
    return f"cx{to_base36(creative_id, 3)}"


def build(
    *,
    marketplace_prefix: str,
    product_id: int,
    channel: str,
    day: date,
    campaign_id: int | None = None,
    creative_id: int | None = None,
    max_length: int,
) -> str:
    if not _PREFIX.match(marketplace_prefix) or not _CHANNEL.match(channel):
        raise InvalidSubId(
            "prefixo do marketplace: exatamente 3 caracteres [a-z0-9]; canal: [a-z0-9]+",
            details={"marketplace_prefix": marketplace_prefix, "channel": channel},
        )
    creative_part = creative_marker(creative_id or 0)
    value = (
        f"{marketplace_prefix}c{to_base36(campaign_id or 0, 4)}p{to_base36(product_id, 6)}"
        f"{creative_part}{day:%Y%m%d}{channel}"
    )
    if len(value) > max_length:
        raise InvalidSubId(
            f"sub_id de {len(value)} caracteres excede SUBID_MAX_LENGTH={max_length}",
            details={"sub_id": value, "max_length": max_length},
        )
    return value


def parse(sub_id: str) -> SubIdParts:
    """Inverso de `build`. Usado na ingestão para achar o produto de uma venda."""
    match = _PATTERN.match(sub_id or "")
    if match is None:
        raise InvalidSubId("sub_id fora do formato esperado", details={"sub_id": sub_id})
    try:
        day = date(
            int(match["date"][:4]), int(match["date"][4:6]), int(match["date"][6:])
        )
    except ValueError as exc:
        raise InvalidSubId("data inválida no sub_id", details={"sub_id": sub_id}) from exc

    campaign = int(match["campaign"], 36)
    creative = int(match["creative"] or match["creative_wide"], 36)
    return SubIdParts(
        marketplace=match["mp"],
        campaign_id=campaign or None,
        product_id=int(match["product"], 36),
        creative_id=creative or None,
        channel=match["channel"],
        day=day,
    )
