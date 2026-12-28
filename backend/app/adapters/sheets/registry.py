from app.adapters.sheets.google_sheets import GoogleSheets, SheetsError, credentials_info
from app.core.config import Settings


def get_pin_sheet(settings: Settings, *, tab: str | None = None) -> GoogleSheets | None:
    """A planilha "Pins do dia", ou None quando a entrega por planilha não está configurada.

    Configurada = ID da planilha + credencial. Credencial presente com ID vazio (ou o
    contrário) é configuração pela metade e falha alto, em vez de cair em silêncio no
    WhatsApp sem ninguém perceber.
    """
    has_id = bool(settings.google_sheets_spreadsheet_id)
    has_credential = bool(
        settings.google_service_account_json.get_secret_value().strip()
        or settings.google_service_account_file
    )
    if not has_id and not has_credential:
        return None
    if has_id != has_credential:
        raise SheetsError(
            "configuração pela metade: defina GOOGLE_SHEETS_SPREADSHEET_ID e a credencial "
            "(GOOGLE_SERVICE_ACCOUNT_JSON ou GOOGLE_SERVICE_ACCOUNT_FILE)"
        )
    info = credentials_info(
        json_text=settings.google_service_account_json.get_secret_value(),
        file_path=settings.google_service_account_file,
    )
    return GoogleSheets(
        spreadsheet_id=settings.google_sheets_spreadsheet_id,
        tab=tab or settings.google_sheets_tab,
        info=info,
    )


def get_amazon_sheet(settings: Settings) -> GoogleSheets | None:
    """A aba da Amazon da mesma planilha (mesma credencial)."""
    return get_pin_sheet(settings, tab=settings.google_sheets_amazon_tab)


def get_test_sheet(settings: Settings) -> GoogleSheets | None:
    """A aba "Teste IG" da mesma planilha (mesma credencial)."""
    return get_pin_sheet(settings, tab=settings.google_sheets_test_tab)
