from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from app.domain.cashflow_risk import cashflow_risk
from app.domain.enums import CouponType, MarketDataSource, PriceType, QuoteKind
from app.domain.errors import IncompleteMarketDataError, StaleMarketDataError
from app.domain.market_data import NormalizedBondData

RUS30_ISIN = "XS0114288789"
# Минфин, приказ от 03.12.2024 № 530, приложения 1 и 2. Таблицы для замещающего
# выпуска прямо привязаны к периодам и амортизации госвыпуска SK-0-CM-128.
TERMS_REFERENCE = "Минфин № 530, приложения 1–2"
COUPON_RATE = Decimal("0.075")
PRINCIPAL_PAYMENT = Decimal("0.005")
FIRST_PERIOD_START = date(2024, 9, 30)
PAYMENT_DATES = tuple(
    date(year, month, day)
    for year in range(2025, 2031)
    for month, day in ((3, 31), (9, 30))
    if (year, month) <= (2030, 3)
)


def _money(value: object, name: str) -> Decimal:
    try:
        parsed = Decimal(str(value))
        if parsed.is_finite() and parsed > 0:
            return parsed
    except InvalidOperation:
        pass
    raise IncompleteMarketDataError(f"MOEX: некорректное значение «{name}» для Россия‑2030")


def rus30_cashflows(as_of: date, nominal: Decimal) -> tuple[Decimal, list[tuple[date, Decimal]]]:
    """НКД 30/360 и оставшиеся купоны с погашением долга в USD на одну бумагу."""
    future = [day for day in PAYMENT_DATES if day > as_of]
    if not FIRST_PERIOD_START <= as_of < PAYMENT_DATES[-1]:
        raise IncompleteMarketDataError("Дата оценки вне проверенного графика Россия‑2030")
    if nominal != PRINCIPAL_PAYMENT * len(future):
        raise IncompleteMarketDataError("Остаток номинала MOEX расходится с графиком Россия‑2030")
    previous = max(day for day in (FIRST_PERIOD_START, *PAYMENT_DATES) if day <= as_of)
    days = (as_of.year - previous.year) * 360 + (as_of.month - previous.month) * 30
    days += min(as_of.day, 30) - min(previous.day, 30)
    accrued = nominal * COUPON_RATE * Decimal(days) / 360

    payments = []
    remaining = nominal
    for day in future:
        payments.append((day, remaining * COUPON_RATE / 2 + PRINCIPAL_PAYMENT))
        remaining -= PRINCIPAL_PAYMENT
    return accrued, payments


def normalize_rus30(
    security: dict,
    quote: dict,
    issuer: dict,
    trade_date: date,
    fetched_at: datetime,
    *,
    historical: bool,
) -> NormalizedBondData:
    board = security["BOARDID"]
    settlement_currency = {"SUR": "RUB", "RUB": "RUB", "USD": "USD"}.get(security["CURRENCYID"])
    expected_currency = {"TQCB": "RUB", "TQOD": "USD"}.get(board)
    if (
        security["ISIN"] != RUS30_ISIN
        or issuer.get("isin") != RUS30_ISIN
        or security["SECID"] != RUS30_ISIN
        or quote["SECID"] != RUS30_ISIN
        or quote["BOARDID"] != board
        or expected_currency is None
        or settlement_currency != expected_currency
        or security["FACEUNIT"] != "USD"
        or security["MATDATE"] != PAYMENT_DATES[-1].isoformat()
        or _money(security["COUPONPERCENT"], "ставка купона") / 100 != COUPON_RATE
    ):
        raise IncompleteMarketDataError("MOEX: режим торгов или условия Россия‑2030 изменились")

    quote_date = quote["TRADEDATE"] if historical else quote["SYSTIME"][:10]
    if quote_date != trade_date.isoformat() or (quote.get("NUMTRADES") or 0) <= 0:
        raise StaleMarketDataError("MOEX: нет сделки по Россия‑2030 на дату котировки")
    settlement_date = None if historical else date.fromisoformat(security["SETTLEDATE"])
    accrual_date = settlement_date or trade_date
    if accrual_date < trade_date:
        raise StaleMarketDataError("Дата денежных расчётов раньше даты котировки")
    nominal = _money(security["FACEVALUE"], "остаток номинала в USD")
    if (
        not historical
        and _money(security["FACEVALUEONSETTLEDATE"], "номинал на дату расчётов") != nominal
    ):
        raise IncompleteMarketDataError("Номинал меняется между датой сделки и датой расчётов")

    price_field = "CLOSE" if historical else "LAST"
    clean_percent = _money(quote[price_field], "цена в процентах от номинала")
    accrued, payments = rus30_cashflows(accrual_date, nominal)
    dirty_usd = nominal * clean_percent / 100 + accrued
    duration, convexity = cashflow_risk(accrual_date, dirty_usd, payments)

    return NormalizedBondData(
        isin=RUS30_ISIN,
        source=MarketDataSource.MOEX,
        currency="USD",
        settlement_currency=settlement_currency,
        nominal_per_bond=nominal,
        quote_kind=QuoteKind.PERCENT,
        quote_value=clean_percent,
        price_type=PriceType.CLEAN,
        quote_source=f"MOEX ISS {board} {price_field}; НКД 30/360; выплаты: {TERMS_REFERENCE}",
        quote_as_of_date=trade_date,
        fetched_at=fetched_at,
        coupon_type=CouponType.FIXED,
        coupon_frequency=2,
        accrued_per_bond=accrued,
        accrued_as_of_date=accrual_date,
        settlement_date=settlement_date,
        modified_duration=duration,
        convexity=convexity,
        risk_as_of_date=trade_date,
        board_id=board,
        provider_instrument_id=RUS30_ISIN,
        issue_name=security.get("SECNAME") or issuer.get("name"),
        issuer_name=issuer.get("emitent_title"),
    )
