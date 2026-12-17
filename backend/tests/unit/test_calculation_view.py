import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.api.calculation_view import calculation_view


def saved_calculation(**snapshot_fields):
    now = datetime(2026, 12, 9, 12, tzinfo=UTC)
    snapshot = SimpleNamespace(
        isin="RU000A10DJR7",
        issue_name="Saved issue",
        issuer_name="Saved issuer",
        currency="RUB",
        coupon_type="floating",
        source="moex",
        quote_as_of_date=date(2026, 12, 9),
        quote_source="MOEX ISS",
        quote_lag_sessions=None,
        offer_date_used=None,
        settlement_currency=None,
        quote_kind="amount",
        quote_value=Decimal("1006.75"),
        price_type="dirty",
        nominal_per_bond=Decimal("1000"),
        accrued_per_bond=Decimal("5.15"),
        accrued_as_of_date=date(2026, 12, 10),
        coupon_frequency=12,
        risk_as_of_date=None,
        fetched_at=now,
        settlement_date=date(2026, 12, 10),
        board_id="TQCB",
    )
    for name, value in snapshot_fields.items():
        setattr(snapshot, name, value)
    trade = SimpleNamespace(
        snapshot=snapshot,
        snapshot_id=uuid.uuid4(),
        fx_snapshot_id=uuid.uuid4(),
        quantity=20,
        current_fair_value=Decimal("20135"),
        dv01=Decimal("-0.1677916666666666666666666667"),
        duration_used=Decimal("0.08333333333333333333333333333"),
        convexity_used=Decimal(0),
        fx_rate_rub=Decimal(1),
        fx_source="RUB",
        fx_effective_date=date(2026, 12, 9),
        fx_snapshot=SimpleNamespace(fetched_at=now),
    )
    return SimpleNamespace(
        id=uuid.uuid4(),
        requested_at=now,
        calculated_at=now,
        market_date=date(2026, 12, 9),
        warnings=[],
        trades=[trade],
    )


@pytest.mark.parametrize(
    ("kind", "price_type", "quote", "expected"),
    [
        ("amount", "dirty", "1006.75", "1006.75"),
        ("amount", "clean", "1001.60", "1006.75"),
        ("percent", "dirty", "100.675", "1006.750"),
        ("percent", "clean", "100.160", "1006.750"),
    ],
)
def test_details_reconstruct_price_only_from_saved_snapshot(kind, price_type, quote, expected):
    calculation = saved_calculation(
        quote_kind=kind, price_type=price_type, quote_value=Decimal(quote)
    )
    row = calculation_view(calculation)["trades"][0]
    assert row["dirty_price_per_bond"] == expected
    assert row["quote_value"] == quote
    assert row["nominal_per_bond"] == "1000"
    assert row["accrued_per_bond"] == "5.15"
    assert row["duration_used"] == "0.08333333333333333333333333333"
    assert row["convexity_used"] == "0"
    assert row["coupon_frequency"] == 12
    assert row["risk_as_of_date"] is None
    assert row["accrued_as_of_date"] == row["settlement_date"] == "2026-12-10"
    assert row["market_fetched_at"] == "2026-12-09T12:00:00+00:00"
    assert row["fair_value_rub"] == str(calculation.trades[0].current_fair_value)
    assert row["dv01_rub"] == str(calculation.trades[0].dv01)


@pytest.mark.parametrize(
    "fields",
    [
        {"quote_kind": "percent", "nominal_per_bond": None},
        {"price_type": "clean", "accrued_per_bond": None},
    ],
)
def test_old_incomplete_snapshot_does_not_invent_price_or_change_stored_result(fields):
    calculation = saved_calculation(**fields)
    row = calculation_view(calculation)["trades"][0]
    assert row["dirty_price_per_bond"] is None
    assert row["fair_value_rub"] == "20135"
    assert row["dv01_rub"] == "-0.1677916666666666666666666667"


def test_history_keeps_saved_metrics_without_legacy_horizon_details():
    calculation = saved_calculation(
        offer_date_used=date(2027, 1, 26), quote_source="MOEX ISS; риск к оферте 2027-01-26"
    )
    row = calculation_view(calculation)["trades"][0]
    assert "offer_date_used" not in row
    assert row["quote_source"] is None
    assert row["dv01_rub"] == str(calculation.trades[0].dv01)
