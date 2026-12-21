"""Tema do pin, título de busca e frase de benefício. Regras puras, sem banco.

O Pinterest funciona como busca: o título precisa dizer o que o produto é e para que serve, não
repetir o anúncio do marketplace (caixa alta, "frete grátis", "promoção", palavras empilhadas).
O tema agrupa pins para medir clique de saída por assunto; pet e casa/utilidades pesam um pouco
mais porque foram os temas das vendas e dos cliques, mas nenhum board é fechado.
"""

import re
import unicodedata

MAX_TITLE = 100
CORE_MAX = 62          # parte "produto" do título; o resto é uso/benefício
BENEFIT_MAX_WORDS = 5
THEME_WEIGHT = {"pet": 1.15, "casa": 1.15}   # peso na ordenação por comissão

NOISE = frozenset({
    "promocao", "promoção", "oferta", "ofertas", "frete", "gratis", "grátis", "original",
    "envio", "imediato", "imediata", "pronta", "entrega", "lancamento", "lançamento",
    "novo", "nova", "premium", "top", "barato", "barata", "melhor", "kit", "unidade",
    "unidades", "promo", "queima", "estoque", "100%", "oficial", "importado", "importada",
    "atacado", "revenda", "brinde", "full", "hot", "sale", "outlet", "liquidacao",
    "liquidação",
})
SMALL = frozenset({"de", "da", "do", "das", "dos", "para", "com", "e", "em", "a", "o", "no", "na"})

# tema -> (palavras no título/categoria, frase de benefício de até 5 palavras)
THEMES: list[tuple[str, tuple[str, ...], str]] = [
    ("pet", ("gato", "gatos", "cachorro", "cao", "cão", "caes", "cães", "pet", "pets",
             "coleira", "racao", "ração", "bebedouro", "comedouro", "areia sanitaria",
             "arranhador"), "Conforto e cuidado pro pet"),
    ("casa", ("casa", "cozinha", "organizador", "armario", "armário", "banheiro", "lavanderia",
              "limpeza", "utilidades", "domestic", "domést", "cabide", "pote", "panela",
              "decoracao", "decoração", "porta", "gaveta", "prateleira", "tapete",
              "sala", "quarto"), "Praticidade pro dia a dia"),
    ("bebe", ("bebe", "bebê", "infantil", "maternidade", "crianca", "criança", "fralda"),
     "Mais conforto pro bebê"),
    ("beleza", ("beleza", "skincare", "maquiagem", "cabelo", "creme", "perfume", "cuidados",
                "hidratante", "protetor solar"), "Cuidado pessoal sem complicação"),
    ("moda", ("moda", "roupa", "bolsa", "calcado", "calçado", "tenis", "tênis", "camiseta",
              "vestido", "mochila", "acessorios", "acessórios"), "Estilo pro dia a dia"),
    ("eletronicos", ("eletronico", "eletrônico", "celular", "fone", "carregador", "cabo",
                     "smart", "bluetooth", "camera", "câmera", "tv", "informatica",
                     "informática"), "Tecnologia que facilita a rotina"),
    ("esporte", ("esporte", "fitness", "academia", "treino", "bicicleta", "yoga"),
     "Pra treinar com mais conforto"),
]
DEFAULT_THEME = "outros"


def _plain(text: str) -> str:
    return unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()


def theme_of(title: str, category: str | None = None) -> str:
    haystack = _plain(f"{title} {category or ''}")
    words = set(re.findall(r"[a-z0-9]+", haystack))
    for theme, keys, _ in THEMES:
        for key in keys:
            k = _plain(key)
            if (" " in k and k in haystack) or k in words:
                return theme
    return DEFAULT_THEME


def theme_weight(theme: str) -> float:
    return THEME_WEIGHT.get(theme, 1.0)


def benefit_phrase(theme: str) -> str | None:
    """Frase curta (máx. 5 palavras) para a faixa do criativo; None se o tema não tem."""
    for name, _, phrase in THEMES:
        if name == theme:
            return phrase
    return None


def _title_case(word: str) -> str:
    if word.lower() in SMALL:
        return word.lower()
    return word if not word.isupper() or len(word) <= 3 else word.capitalize()


def clean_product_name(title: str) -> str:
    """Nome do produto sem ruído de marketplace, sem caixa alta, sem palavra repetida."""
    text = re.sub(r"[\[\](){}|/\\*+•★☆✅🔥]+", " ", title)
    text = re.sub(r"\s+[-–—]\s+", " ", text)
    seen: set[str] = set()
    out: list[str] = []
    for raw in text.split():
        word = raw.strip(",.;:!?\"'")
        key = _plain(word)
        if not word or key in NOISE or key in seen:
            continue
        if not key.isdigit() or len(out) > 0:
            seen.add(key)
        out.append(_title_case(word))
    return " ".join(out)


def _cut(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    while cut.split() and cut.split()[-1].lower() in SMALL:   # não termina em "de", "para"...
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(",.-– ")


def search_title(product_title: str, theme: str | None = None,
                 category: str | None = None) -> str:
    """Produto + uso/benefício (+ público quando aparece), até 100 caracteres.

    Ex.: "Fonte De Água Para Gatos Fonte Bebedouro 2L Silenciosa" ->
         "Fonte de Água para Gatos Bebedouro 2L Silenciosa – Cuidado e conforto pro seu pet".
    """
    theme = theme or theme_of(product_title, category)
    core = _cut(clean_product_name(product_title), CORE_MAX) or _cut(product_title.strip(),
                                                                       CORE_MAX)
    benefit = benefit_phrase(theme)
    title = f"{core} – {benefit}" if benefit and _plain(benefit) not in _plain(core) else core
    return _cut(title, MAX_TITLE)
