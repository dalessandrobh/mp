"""Imagem do pin: foto do produto num quadro vertical 2:3, servida pelo nosso domínio.

Por que existe: o Pinterest distribui melhor o formato vertical, e buscar a foto direto do
CDN do marketplace falha quando ele bloqueia ou troca o endereço. Servida daqui, a URL é
estável — e é a mesma que a publicação pela API vai usar quando o acesso Standard sair.

Só busca imagem cujo endereço está no banco (nunca um parâmetro da requisição) e cujo
domínio é do marketplace: sem isso o endpoint viraria um proxy aberto para qualquer URL.
"""

import io
from decimal import Decimal
from functools import lru_cache
from urllib.parse import urlparse

import httpx
from PIL import Image, ImageDraw, ImageFont, ImageOps

CANVAS = (1000, 1500)
MAX_BYTES = 8_000_000
ALLOWED_DOMAINS = ("shopee.com.br", "shopee.com", "susercontent.com", "shopeemobile.com")


class ImageUnavailable(Exception):
    """A foto não pôde ser obtida ou lida."""


def is_allowed(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "https" and any(
        host == domain or host.endswith(f".{domain}") for domain in ALLOWED_DOMAINS
    )


def fetch(url: str) -> bytes:
    if not is_allowed(url):
        raise ImageUnavailable("domínio da imagem não permitido")
    try:
        # Sem seguir redirect: um redirect poderia levar a um destino fora da lista.
        response = httpx.get(url, timeout=10.0, follow_redirects=False)
    except httpx.HTTPError as exc:
        raise ImageUnavailable(f"falha ao buscar a imagem: {exc}") from exc
    if response.status_code != 200:
        raise ImageUnavailable(f"o CDN respondeu {response.status_code}")
    if len(response.content) > MAX_BYTES:
        raise ImageUnavailable("imagem grande demais")
    return response.content


BAND_HEIGHT = 400
# Só dois estilos: faixa escura (preço normal) e faixa vermelha (quando há desconto real).
STYLE_NORMAL = {"band": (27, 42, 65), "text": (255, 255, 255), "accent": (255, 214, 10)}
STYLE_DISCOUNT = {"band": (198, 40, 40), "text": (255, 255, 255), "accent": (255, 235, 59)}
FONT_PATHS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "DejaVuSans-Bold.ttf",
)
PRICE_SIZE, DISCOUNT_SIZE, BENEFIT_SIZE = 140, 78, 58   # nada de texto pequeno


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in FONT_PATHS:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def _brl(value: Decimal) -> str:
    whole, cents = f"{Decimal(value):.2f}".split(".")
    return f"R$ {int(whole):,}".replace(",", ".") + f",{cents}"


def discount_pct(price: Decimal | None, original: Decimal | None) -> int | None:
    """Desconto real em % inteiro (só se o preço original é maior que o atual), senão None."""
    if price is None or not original or Decimal(original) <= Decimal(price):
        return None
    pct = int(((Decimal(original) - Decimal(price)) / Decimal(original) * 100).to_integral_value())
    return pct if pct >= 5 else None


def _photo(raw: bytes) -> Image.Image:
    try:
        image = ImageOps.exif_transpose(Image.open(io.BytesIO(raw)))
        if image.mode in ("RGBA", "LA", "P"):
            image = image.convert("RGBA")
            flat = Image.new("RGB", image.size, "white")
            flat.paste(image, mask=image.getchannel("A"))
            image = flat
        else:
            image = image.convert("RGB")
    except Exception as exc:  # Pillow levanta vários tipos para arquivo inválido
        raise ImageUnavailable(f"imagem ilegível: {exc}") from exc
    return image


def render(raw: bytes) -> bytes:
    """Foto inteira (sem cortar o produto), centralizada em fundo branco 1000x1500."""
    image = _photo(raw)
    fitted = ImageOps.contain(image, CANVAS)
    canvas = Image.new("RGB", CANVAS, "white")
    canvas.paste(fitted, ((CANVAS[0] - fitted.width) // 2, (CANVAS[1] - fitted.height) // 2))
    out = io.BytesIO()
    canvas.save(out, format="JPEG", quality=88, optimize=True)
    return out.getvalue()


def render_with_price(raw: bytes, *, price: Decimal, original_price: Decimal | None = None,
                      benefit: str | None = None) -> bytes:
    """Foto exata do produto + faixa limpa embaixo: preço atual grande, desconto (se houver) e
    um benefício curto. 1000x1500, sem marca d'água, sem botões nem ícones."""
    image = _photo(raw)
    photo_h = CANVAS[1] - BAND_HEIGHT
    fitted = ImageOps.contain(image, (CANVAS[0], photo_h))
    canvas = Image.new("RGB", CANVAS, "white")
    canvas.paste(fitted, ((CANVAS[0] - fitted.width) // 2, (photo_h - fitted.height) // 2))
    pct = discount_pct(price, original_price)
    style = STYLE_DISCOUNT if pct else STYLE_NORMAL
    draw = ImageDraw.Draw(canvas)
    draw.rectangle([0, photo_h, CANVAS[0], CANVAS[1]], fill=style["band"])
    margin = 48
    price_text = _brl(price)
    price_font = _font(PRICE_SIZE)
    while draw.textlength(price_text, font=price_font) > CANVAS[0] - 2 * margin:
        price_font = _font(price_font.size - 8)   # preço enorme (R$ 12.345,67) ainda cabe
    draw.text((margin, photo_h + 24), price_text, font=price_font, fill=style["text"])
    y = photo_h + 24 + price_font.size + 22
    if pct:
        draw.text((margin, y), f"{pct}% OFF", font=_font(DISCOUNT_SIZE), fill=style["accent"])
        y += DISCOUNT_SIZE + 18
    if benefit:
        font = _font(BENEFIT_SIZE)
        while draw.textlength(benefit, font=font) > CANVAS[0] - 2 * margin:
            font = _font(font.size - 4)
        draw.text((margin, CANVAS[1] - font.size - 34), benefit, font=font,
                  fill=style["text"])
    out = io.BytesIO()
    canvas.save(out, format="JPEG", quality=90, optimize=True)
    return out.getvalue()


@lru_cache(maxsize=64)
def pin_image(url: str) -> bytes:
    return render(fetch(url))


@lru_cache(maxsize=64)
def pin_image_with_price(url: str, price: str, original_price: str | None,
                         benefit: str | None) -> bytes:
    return render_with_price(
        fetch(url), price=Decimal(price),
        original_price=Decimal(original_price) if original_price else None, benefit=benefit)
