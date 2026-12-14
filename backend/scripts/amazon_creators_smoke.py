"""Teste de leitura da Amazon Creators API: confere credencial e elegibilidade. Não grava nada.

Uso (dentro do container do backend, que enxerga /run/mp-secrets):
    python scripts/amazon_creators_smoke.py /run/mp-secrets/amazon.env SEU-TAG-20

O arquivo tem CREATORS_CREDENTIAL_ID, CREATORS_CREDENTIAL_SECRET e CREATORS_CREDENTIAL_VERSION.
Nunca imprime o segredo nem o token. Resultado esperado hoje, sem vendas qualificadas:
HTTP 403 com reason AssociateNotEligible (credencial boa, conta ainda sem acesso aos dados).
"""

import re
import sys

import httpx

# Versão da credencial -> endpoint de token (doc da Amazon, "Get started").
TOKEN_URLS = {
    "3.1": "https://api.amazon.com/auth/o2/token",      # NA: US, CA, MX, BR
    "3.2": "https://api.amazon.co.uk/auth/o2/token",    # EU
    "3.3": "https://api.amazon.co.jp/auth/o2/token",    # FE
}
API = "https://creatorsapi.amazon"
MARKETPLACE = "www.amazon.com.br"


def load(path: str) -> dict[str, str]:
    values = {}
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if "=" in line and not line.lstrip().startswith("#"):
                key, _, value = line.partition("=")
                values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def main(path: str, tag: str) -> int:
    cfg = load(path)
    missing = [k for k in ("CREATORS_CREDENTIAL_ID", "CREATORS_CREDENTIAL_SECRET",
                           "CREATORS_CREDENTIAL_VERSION") if not cfg.get(k)]
    if missing:
        print("faltam no arquivo:", ", ".join(missing))
        return 2
    match = re.search(r"3\.[123]", cfg["CREATORS_CREDENTIAL_VERSION"])
    version = match.group(0) if match else cfg["CREATORS_CREDENTIAL_VERSION"]
    token_url = TOKEN_URLS.get(version)
    if token_url is None:
        print(f"versão de credencial desconhecida: {version!r} (esperado 3.1, 3.2 ou 3.3)")
        return 2
    print(f"versão {version} -> token em {token_url}")

    token = httpx.post(token_url, timeout=20, json={
        "grant_type": "client_credentials",
        "client_id": cfg["CREATORS_CREDENTIAL_ID"],
        "client_secret": cfg["CREATORS_CREDENTIAL_SECRET"],
        "scope": "creatorsapi::default",
    })
    print("token: HTTP", token.status_code)
    if token.status_code != 200:
        print("  resposta:", token.text[:300].replace(cfg["CREATORS_CREDENTIAL_SECRET"], "***"))
        return 1
    access = token.json()["access_token"]
    print("  token recebido (não impresso), expira em", token.json().get("expires_in"), "s")

    response = httpx.post(
        f"{API}/catalog/v1/searchItems", timeout=30,
        headers={"Authorization": f"Bearer {access}", "Content-Type": "application/json",
                 "x-marketplace": MARKETPLACE},
        json={"marketplace": MARKETPLACE, "partnerTag": tag, "keywords": "organizador de gavetas",
              "itemCount": 3, "resources": ["itemInfo.title", "offersV2.listings.price"]},
    )
    print("searchItems: HTTP", response.status_code)
    try:
        body = response.json()
    except ValueError:
        print("  resposta não é JSON:", response.text[:300])
        return 1
    if response.status_code == 200:
        items = (body.get("searchResult") or {}).get("items") or []
        print(f"  OK: {len(items)} item(ns). A conta TEM acesso aos dados de produto.")
        for item in items:
            title = ((item.get("itemInfo") or {}).get("title") or {}).get("displayValue")
            print("   -", item.get("asin"), (title or "")[:70])
        return 0
    print("  type:", body.get("type"), "| reason:", body.get("reason"))
    print("  message:", body.get("message"))
    if body.get("reason") == "AssociateNotEligible":
        print("  => credencial válida, mas a conta ainda não atende à elegibilidade "
              "(10 vendas qualificadas em 30 dias). Se acabou de criar, espere até 48 h.")
    return 1


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2]))
