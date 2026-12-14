"""ASIN e link de afiliado da Amazon Brasil. Regra pura.

O link é o da própria Amazon com a tag de associado, no formato que a Amazon documenta:
`https://www.amazon.com.br/dp/<ASIN>?tag=<id-de-associado>`. Não passa pelo redirecionamento
`/go/` do MP: não conferimos ainda se o Acordo de Operação da Amazon permite redirecionar o link
de afiliado por um domínio próprio, então o link vai direto.
"""

import re

_ASIN = re.compile(r"^[A-Z0-9]{10}$")
_IN_URL = re.compile(r"/(?:dp|gp/product|gp/aw/d|d)/([A-Za-z0-9]{10})(?:[/?#]|$)")
_TAG = re.compile(r"^[A-Za-z0-9_-]{3,40}$")

BASE = "https://www.amazon.com.br/dp"
# Frase exigida pela Amazon na divulgação de afiliado.
DISCLOSURE = "Como Associado da Amazon, eu ganho com compras qualificadas. #publi"


class InvalidAmazonInput(ValueError):
    pass


def parse_asin(value: str) -> str:
    """O ASIN, vindo do ASIN puro ou de um link de produto da Amazon."""
    text = (value or "").strip()
    found = _IN_URL.search(text)
    candidate = found.group(1) if found else text
    candidate = candidate.upper()
    if not _ASIN.match(candidate):
        raise InvalidAmazonInput(
            f"ASIN inválido: {value!r} (são 10 letras/números, ex.: B0XXXXXXXX)"
        )
    return candidate


def affiliate_url(asin: str, tag: str) -> str:
    if not _TAG.match(tag or ""):
        raise InvalidAmazonInput("AMAZON_PARTNER_TAG ausente ou inválida")
    return f"{BASE}/{asin}?tag={tag}"
