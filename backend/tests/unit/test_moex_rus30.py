from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.domain.errors import IncompleteMarketDataError
from app.providers.moex_rus30 import RUS30_ISIN, normalize_rus30, rus30_cashflows
from app.services.calculation import calculate_trade_metrics


def test_remaining_principal_coupon_and_accrual_follow_published_schedule():
    accrued, payments = rus30_cashflows(date(2026, 12, 17), Decimal("0.035"))
    assert accrued == Decimal("0.035") * Decimal("0.075") * 77 / 360
    assert len(payments) == 7
    assert payments[0] == (date(2027, 3, 31), Decimal("0.0063125"))
    assert payments[-1] == (date(2030, 3, 31), Decimal("0.0051875"))
    with pytest.raises(IncompleteMarketDataError, match="Остаток номинала"):
        rus30_cashflows(date(2026, 12, 17), Decimal("0.07"))


def test_ruble_trading_uses_dollar_accrual_and_applies_fx_only_once():
    trade_date = date(2026, 12, 16)
    fetched = datetime(2026, 12, 17, tzinfo=UTC)
    security = dict(
        ISIN=RUS30_ISIN,
        SECID=RUS30_ISIN,
        BOARDID="TQCB",
        FACEUNIT="USD",
        CURRENCYID="SUR",
        FACEVALUE="0.035",
        FACEVALUEONSETTLEDATE="0.035",
        MATDATE="2030-03-31",
        COUPONPERCENT="7.5",
        SETTLEDATE="2026-12-17",
        ACCRUEDINT="0.046803",
    )
    quote = dict(
        SECID=RUS30_ISIN,
        BOARDID="TQCB",
        LAST="102.1111",
        NUMTRADES=9,
        SYSTIME="2026-12-16 23:50:42",
    )
    bond = normalize_rus30(
        security, quote, {"isin": RUS30_ISIN}, trade_date, fetched, historical=False
    )
    assert (bond.currency, bond.settlement_currency) == ("USD", "RUB")
    assert bond.accrued_per_bond < Decimal("0.001")
    assert bond.quote_as_of_date == bond.risk_as_of_date == trade_date
    assert bond.accrued_as_of_date == date(2026, 12, 17)
    result = calculate_trade_metrics(bond, 1000, Decimal("83.7233"))
    assert abs(result.current_fair_value_rub - Decimal("3039.184534999666666666666666")) < Decimal(
        "1e-20"
    )
    assert -1 < result.dv01_rub < 0

    historical = normalize_rus30(
        security,
        {**quote, "TRADEDATE": trade_date.isoformat(), "CLOSE": "102.1111"},
        {"isin": RUS30_ISIN},
        trade_date,
        fetched,
        historical=True,
    )
    assert historical.settlement_date is None
    assert historical.accrued_as_of_date == trade_date
    assert historical.accrued_per_bond < bond.accrued_per_bond
