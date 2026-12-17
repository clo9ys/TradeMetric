from datetime import date
from decimal import Decimal, localcontext

from app.domain.errors import IncompleteMarketDataError


def cashflow_risk(
    settlement: date, dirty_price: Decimal, payments: list[tuple[date, Decimal]]
) -> tuple[Decimal, Decimal]:
    """Чувствительность к эффективной годовой доходности, Actual/365."""
    with localcontext() as context:
        context.prec = 34
        cashflows = [(Decimal((day - settlement).days) / 365, amount) for day, amount in payments]
        if dirty_price <= 0 or not cashflows or any(t <= 0 or p <= 0 for t, p in cashflows):
            raise IncompleteMarketDataError(
                "Некорректная цена или денежные потоки для расчёта риска"
            )

        # q = ln(1 + Y). Сумма PV убывает по q для положительных выплат.
        def value(q: Decimal) -> Decimal:
            return sum(amount * (-q * t).exp() for t, amount in cashflows)

        low, high = Decimal(-8), Decimal(8)
        if not value(low) >= dirty_price >= value(high):
            raise IncompleteMarketDataError("Не удалось определить доходность по этой цене")
        for _ in range(100):
            middle = (low + high) / 2
            if value(middle) > dirty_price:
                low = middle
            else:
                high = middle
        q = (low + high) / 2
        growth = q.exp()
        discounted = [(t, amount * (-q * t).exp()) for t, amount in cashflows]
        duration = sum(t * pv for t, pv in discounted) / (dirty_price * growth)
        convexity = sum(t * (t + 1) * pv for t, pv in discounted) / (dirty_price * growth**2)
        return duration, convexity
