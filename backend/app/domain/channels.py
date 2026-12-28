"""Canais de tráfego: o campo `channel` do link (e o último trecho do sub_id).

O canal é um campo próprio no banco (`affiliate_links.channel`, `link_clicks.channel`), então o
KPI soma por ele sem interpretar o texto do sub_id. No sub_id vale o que o sub_id já exige:
só letras e dígitos (a Shopee recusa hífen), por isso `igdireto` e não `ig-direto`.

Variantes do teste "produto direto × hub" (UC7): `igdireto`/`ighub`, `fbdireto`/`fbhub`,
`pindireto`/`pinhub`. A família (`ig`, `fb`, `pin`) é o canal sem o sufixo.
"""

from dataclasses import dataclass

DIRECT = "direto"
HUB = "hub"


@dataclass(frozen=True)
class Channel:
    code: str
    label: str
    organic: bool = True


_BASE = (
    Channel("pin", "Pinterest"),
    Channel("fb", "Facebook"),
    Channel("ig", "Instagram"),
    Channel("hub", "Hub de achadinhos"),
    Channel("whatsapp", "WhatsApp"),
    Channel("wa", "WhatsApp (antigo)"),
    Channel("pinads", "Pinterest pago", organic=False),
)
_TEST_FAMILIES = ("pin", "fb", "ig")

CHANNELS: dict[str, Channel] = {c.code: c for c in _BASE}
for _fam in _TEST_FAMILIES:
    _name = CHANNELS[_fam].label
    for _suffix, _txt in ((DIRECT, "produto direto"), (HUB, "via hub")):
        _code = f"{_fam}{_suffix}"
        CHANNELS[_code] = Channel(_code, f"{_name} ({_txt})")

ORGANIC_CHANNELS = frozenset(c.code for c in CHANNELS.values() if c.organic)
# Canais em que o clique de saída passa pelo nosso redirect: o MP mede sozinho.
MP_MEASURED_SUFFIX = HUB


def is_known(code: str) -> bool:
    return code in CHANNELS


def label(code: str | None) -> str:
    if not code:
        return "Sem canal"
    return CHANNELS[code].label if code in CHANNELS else code


def family(code: str) -> str:
    """`igdireto` -> `ig`; canal sem variante volta igual."""
    for suffix in (DIRECT, HUB):
        if code.endswith(suffix) and code != suffix and code[: -len(suffix)] in CHANNELS:
            return code[: -len(suffix)]
    return code


def measured_by_mp(code: str | None) -> bool:
    """Hub e `...hub`: o clique de saída é nosso. Nos demais, quem informa é o relatório."""
    return bool(code) and code.endswith(MP_MEASURED_SUFFIX)
