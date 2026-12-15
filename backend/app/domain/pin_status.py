"""Status único do pin: Pendente -> Aprovado -> Publicado (ou Erro / Rejeitado).

Uma regra só para o painel (Publicação e Pins do dia) e para a planilha. A ordem de
prioridade é a do que já aconteceu no mundo: um pin publicado continua publicado mesmo que a
planilha ainda diga Pendente; uma decisão humana vale mais que a ausência dela.
"""

PENDENTE, APROVADO, PUBLICADO, ERRO, REJEITADO = (
    "PENDENTE", "APROVADO", "PUBLICADO", "ERRO", "REJEITADO",
)
LABEL = {
    PENDENTE: "Pendente", APROVADO: "Aprovado", PUBLICADO: "Publicado", ERRO: "Erro",
    REJEITADO: "Rejeitado",
}

# Como a planilha escreve (comparado sem acento nem caixa) -> status.
SHEET_WORDS = {
    "pendente": PENDENTE, "aprovado": APROVADO, "publicado": PUBLICADO, "erro": ERRO,
}


def from_sheet(text: str | None) -> str | None:
    return SHEET_WORDS.get(" ".join(str(text or "").split()).casefold())


def resolve(*, post_status: str | None, decision: str | None, sheet: str | None) -> str:
    """`post_status`: social_posts (PUBLISHED/FAILED/BLOCKED/DRY_RUN). `decision`: APPROVED/
    REJECTED, a mais recente. `sheet`: status já normalizado da planilha, se houver."""
    if post_status == "PUBLISHED":
        return PUBLICADO
    if post_status in ("FAILED", "BLOCKED"):
        return ERRO
    if sheet == PUBLICADO:
        return PUBLICADO
    if sheet == ERRO:
        return ERRO
    if decision == "APPROVED":
        return APROVADO
    if decision == "REJECTED":
        return REJEITADO
    return PENDENTE


def sheet_note(status: str, sheet: str | None) -> str | None:
    """Aviso quando a planilha está atrás do que o MP sabe. None se concordam ou sem linha."""
    if sheet is None or sheet == status:
        return None
    if status in (PUBLICADO, ERRO, APROVADO):
        return f"a planilha ainda diz {LABEL.get(sheet, sheet)}"
    return None
