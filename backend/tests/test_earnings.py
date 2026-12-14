from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select

from app.domain.enums import RunStatus, SettlementStatus
from app.models.catalog import Marketplace
from app.models.control import WorkflowRun
from app.models.metrics import ConversionRaw
from app.services import consolidation_service, earnings_service

TODAY = date(2026, 12, 13)


def _marketplace(db):
    existing = db.execute(select(Marketplace)).scalars().first()
    if existing:
        return existing
    m = Marketplace(code="shopee", display_name="Shopee", adapter_class="x")
    db.add(m)
    db.flush()
    return m


def _conv(db, order, day, commission, order_value, status="PENDING", sub_id=None, revision=1,
          settlement=SettlementStatus.PROVISIONAL, fraud="VERIFIED"):
    db.add(ConversionRaw(
        marketplace_id=_marketplace(db).id, source="conversion_report", external_order_id=order,
        sub_id=sub_id, revision=revision, conversion_date=day, commission_value=commission,
        order_value=order_value, status=status, fraud_status=fraud, settlement=settlement,
        payload={},
    ))
    db.flush()


def _covered(db, since, until):
    db.add(WorkflowRun(
        workflow_name=consolidation_service.SYNC_WORKFLOW, status=RunStatus.SUCCESS,
        dry_run=False, started_at=datetime.now(UTC),
        summary={"window": {"since": since.isoformat(), "until": until.isoformat()}},
    ))
    db.flush()


def _day(rows, day):
    return next(r for r in rows if r.date == day)


def test_an_order_without_sub_id_still_counts_for_its_day_and_shows_as_unattributed(db):
    _conv(db, "A1", TODAY - timedelta(days=1), Decimal("3.99"), Decimal("132.90"))
    _covered(db, TODAY - timedelta(days=5), TODAY)

    row = _day(earnings_service.daily(db, days=5, today=TODAY), TODAY - timedelta(days=1))

    assert row.orders == 1 and row.order_value == Decimal("132.90")
    assert row.commission_estimated == Decimal("3.99")
    assert row.commission_unattributed == Decimal("3.99")
    assert row.commission_settled == Decimal("0")


def test_only_the_latest_revision_of_an_order_counts_and_cancelled_is_out(db):
    day = TODAY - timedelta(days=2)
    _conv(db, "B1", day, Decimal("2.70"), Decimal("60.09"), status="UNPAID", revision=1)
    _conv(db, "B1", day, Decimal("0.00"), Decimal("0.00"), status="CANCELLED", revision=2)
    _conv(db, "B2", day, Decimal("5.81"), Decimal("72.68"), status="COMPLETED", sub_id="x",
          settlement=SettlementStatus.SETTLED)
    _covered(db, TODAY - timedelta(days=5), TODAY)

    row = _day(earnings_service.daily(db, days=5, today=TODAY), day)

    assert row.orders == 1
    assert row.commission_estimated == Decimal("5.81") == row.commission_settled
    assert row.commission_unattributed == Decimal("0")


def test_a_day_nobody_synced_is_no_data_not_zero(db):
    _covered(db, TODAY - timedelta(days=2), TODAY)

    rows = earnings_service.daily(db, days=6, today=TODAY)

    assert _day(rows, TODAY).orders == 0 and _day(rows, TODAY).commission_estimated == Decimal("0")
    old = _day(rows, TODAY - timedelta(days=5))
    assert old.orders is None and old.commission_estimated is None and old.covered is False


def test_roi_needs_measured_spend_and_commission(db):
    _conv(db, "C1", TODAY, Decimal("10.00"), Decimal("200"))
    _covered(db, TODAY, TODAY)

    assert _day(earnings_service.daily(db, days=1, today=TODAY), TODAY).roi is None
