from decimal import Decimal

from app.db.models import Calculation, InstrumentSnapshot
from app.services.market_data import MOSCOW


def _dirty_price(snapshot: InstrumentSnapshot) -> str | None:
    """Полная цена из сохранённого снимка, без обращения к текущему рынку."""
    price = snapshot.quote_value
    if snapshot.quote_kind == "percent":
        if snapshot.nominal_per_bond is None:
            return None
        price = price * snapshot.nominal_per_bond / Decimal("100")
    if snapshot.price_type == "clean":
        if snapshot.accrued_per_bond is None:
            return None
        price += snapshot.accrued_per_bond
    return str(price)


def calculation_view(calculation: Calculation) -> dict[str, object]:
    """Представление сохранённого расчёта для таблицы и истории сайта"""
    sources = {trade.snapshot.source for trade in calculation.trades}
    return {
        "calculation_id": str(calculation.id),
        "calculated_at": calculation.calculated_at.isoformat(),
        "market_date": calculation.market_date.isoformat() if calculation.market_date else None,
        "valuation_date": calculation.requested_at.astimezone(MOSCOW).date().isoformat(),
        "warnings": calculation.warnings or [],
        "source": next(iter(sources)) if len(sources) == 1 else "mixed",
        "currency": "RUB",
        "total_dv01_rub": str(sum((trade.dv01 for trade in calculation.trades), Decimal(0))),
        "total_fair_value_rub": str(
            sum((trade.current_fair_value for trade in calculation.trades), Decimal(0))
        ),
        "trades": [
            {
                "isin": trade.snapshot.isin,
                "issue_name": trade.snapshot.issue_name,
                "issuer_name": trade.snapshot.issuer_name,
                "currency": trade.snapshot.currency,
                "coupon_type": trade.snapshot.coupon_type,
                "market_data_source": trade.snapshot.source,
                "snapshot_id": str(trade.snapshot_id),
                "fx_snapshot_id": str(trade.fx_snapshot_id) if trade.fx_snapshot_id else None,
                "quote_as_of_date": trade.snapshot.quote_as_of_date.isoformat(),
                "quote_source": (
                    None
                    if trade.snapshot.offer_date_used
                    or "оферт" in (trade.snapshot.quote_source or "").casefold()
                    else trade.snapshot.quote_source
                ),
                "quote_lag_sessions": trade.snapshot.quote_lag_sessions,
                "quote_kind": trade.snapshot.quote_kind,
                "quote_value": str(trade.snapshot.quote_value),
                "price_type": trade.snapshot.price_type,
                "nominal_per_bond": str(trade.snapshot.nominal_per_bond)
                if trade.snapshot.nominal_per_bond is not None
                else None,
                "accrued_per_bond": str(trade.snapshot.accrued_per_bond)
                if trade.snapshot.accrued_per_bond is not None
                else None,
                "accrued_as_of_date": str(trade.snapshot.accrued_as_of_date)
                if trade.snapshot.accrued_as_of_date
                else None,
                "dirty_price_per_bond": _dirty_price(trade.snapshot),
                "coupon_frequency": trade.snapshot.coupon_frequency,
                "duration_used": str(trade.duration_used),
                "convexity_used": str(trade.convexity_used),
                "risk_as_of_date": str(trade.snapshot.risk_as_of_date)
                if trade.snapshot.risk_as_of_date
                else None,
                "market_fetched_at": trade.snapshot.fetched_at.isoformat(),
                "settlement_date": str(trade.snapshot.settlement_date)
                if trade.snapshot.settlement_date
                else None,
                "board_id": trade.snapshot.board_id,
                "settlement_currency": trade.snapshot.settlement_currency,
                "quantity": trade.quantity,
                "fair_value_rub": str(trade.current_fair_value),
                "dv01_rub": str(trade.dv01),
                "fx_rate_rub": str(trade.fx_rate_rub) if trade.fx_rate_rub is not None else None,
                "fx_source": trade.fx_source,
                "fx_effective_date": str(trade.fx_effective_date)
                if trade.fx_effective_date
                else None,
                "fx_fetched_at": trade.fx_snapshot.fetched_at.isoformat()
                if trade.fx_snapshot
                else None,
            }
            for trade in calculation.trades
        ],
    }
