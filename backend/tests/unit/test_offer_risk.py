from datetime import date
from decimal import Decimal

from app.domain.cashflow_risk import cashflow_risk


def test_known_cashflow_uses_annual_effective_yield_derivatives():
    duration, convexity = cashflow_risk(
        date(2026, 12, 16), Decimal("100"), [(date(2027, 12, 16), Decimal("110"))]
    )
    assert abs(duration - Decimal(1) / Decimal("1.1")) < Decimal("1e-25")
    assert abs(convexity - Decimal(2) / Decimal("1.21")) < Decimal("1e-25")
