"""Fase A: canais, importação do relatório da Shopee e KPI semanal por canal."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.exceptions import DomainError
from app.domain import channels
from app.domain import sub_id as sub_id_format
from app.models.tracking import ShopeeReportRow
from app.services import kpi_service
from app.services import shopee_report_service as svc

PIN = "shpc0000p0001c2cre520261226pin"
HUB = "shpc0000p0001c2cre520261226hub"


def test_every_channel_roundtrips_through_the_sub_id():
    for code in channels.CHANNELS:
        value = sub_id_format.build(
            marketplace_prefix="shp", product_id=1, channel=code, day=date(2026, 12, 26),
            creative_id=5, max_length=48)
        assert sub_id_format.parse(value).channel == code
        assert len(value) <= 48


def test_channel_families_and_who_measures_the_click():
    assert channels.family("igdireto") == "ig" and channels.family("pin") == "pin"
    assert channels.measured_by_mp("hub") and channels.measured_by_mp("ighub")
    assert not channels.measured_by_mp("pin") and not channels.measured_by_mp("igdireto")
    assert "pinads" not in channels.ORGANIC_CHANNELS
    assert {"pin", "fb", "ig", "hub", "whatsapp"} <= channels.ORGANIC_CHANNELS


CSV = f"""data,sub_id,cliques,pedidos,comissao
2026-12-21,{PIN},12,1,"3,45"
21/12/2026,,300,2,5.95
2026-12-22,{HUB},4,0,0
"""


def test_parse_accepts_both_date_formats_and_decimal_styles():
    rows, errors = svc.parse(CSV)
    assert errors == [] and len(rows) == 3
    assert rows[0]["commission"] == Decimal("3.45") and rows[1]["commission"] == Decimal("5.95")
    assert rows[1]["day"] == date(2026, 12, 21) and rows[1]["sub_id"] == ""


def test_semicolon_separator_and_accented_header():
    rows, errors = svc.parse("Data;Sub_ID;Cliques;Pedidos;Comissão\n2026-12-21;;10;1;2,50\n")
    assert errors == [] and rows[0]["clicks"] == 10 and rows[0]["commission"] == Decimal("2.50")


def test_missing_columns_are_refused():
    with pytest.raises(DomainError) as exc:
        svc.parse("data,cliques\n2026-12-21,3\n")
    assert "pedidos" in exc.value.message and "comissao" in exc.value.message


def test_a_bad_row_is_reported_and_the_good_ones_survive():
    rows, errors = svc.parse(
        "data,sub_id,cliques,pedidos,comissao\nontem,,3,0,0\n2026-12-21,,5,0,0\n"
        "2026-12-22,,x,0,0\n")
    assert len(rows) == 1 and len(errors) == 2
    assert errors[0].startswith("linha 2") and errors[1].startswith("linha 4")


def test_same_day_and_sub_id_in_one_file_are_summed():
    rows, _ = svc.parse("data,sub_id,cliques,pedidos,comissao\n"
                        "2026-12-21,,5,1,1.00\n2026-12-21,,3,0,0.50\n")
    assert len(rows) == 1 and rows[0]["clicks"] == 8 and rows[0]["commission"] == Decimal("1.50")


def test_dry_run_writes_nothing_and_reimport_replaces_instead_of_doubling(db):
    preview = svc.import_csv(db, CSV, dry_run=True)
    assert preview.inserted == 3 and db.execute(select(ShopeeReportRow)).first() is None

    first = svc.import_csv(db, CSV)
    assert (first.inserted, first.updated, first.unattributed_rows) == (3, 0, 1)
    again = svc.import_csv(db, CSV)
    assert (again.inserted, again.updated) == (0, 3)
    rows = db.execute(select(ShopeeReportRow)).scalars().all()
    assert len(rows) == 3 and sum(r.clicks for r in rows) == 316
    by_sub = {r.sub_id: r for r in rows}
    assert by_sub[PIN].channel == "pin" and by_sub[PIN].product_id == 1730
    assert by_sub[""].channel is None


def test_weekly_uses_the_report_for_pins_and_the_mp_clicks_for_the_hub(db):
    svc.import_csv(db, CSV)
    week = kpi_service.weekly(db, weeks=2, today=date(2026, 12, 23))
    current = week["weeks"][-1]
    assert current["week_start"] == "2026-12-21"
    by = {c["channel"]: c for c in current["channels"]}
    assert by["pin"]["exit_clicks"] == 12 and by["pin"]["orders"] == 1
    assert by[kpi_service.NO_CHANNEL]["exit_clicks"] == 300
    # Hub sem clique medido pelo MP: sem dado, não 4 do relatório nem zero.
    assert by["hub"]["exit_clicks"] is None and by["hub"]["report_clicks"] == 4
    assert current["exit_clicks"] == 312 and current["orders"] == 3
    assert current["conversion"] == pytest.approx(3 / 312)
    assert current["avg_commission"] == "3.13"  # (3,45 + 5,95 + 0) / 3
    assert week["next_step"] == 500 and week["pct_of_next_step"] == 62.4


def test_weekly_without_any_data_says_no_data(db):
    week = kpi_service.weekly(db, weeks=3, today=date(2026, 12, 23))
    assert week["latest_exit_clicks"] is None and week["pct_of_next_step"] is None
    assert all(w["exit_clicks"] is None and w["conversion"] is None for w in week["weeks"])
    assert week["last_report_day"] is None
