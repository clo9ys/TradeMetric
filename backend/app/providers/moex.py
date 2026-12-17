from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation

from app.domain.cashflow_risk import cashflow_risk
from app.domain.enums import CouponType, MarketDataSource, PriceType, QuoteKind
from app.domain.errors import (
    IncompleteMarketDataError,
    InstrumentNotFoundError,
    StaleMarketDataError,
    UnsupportedInstrumentError,
)
from app.domain.isin import validate_isin
from app.domain.market_data import NormalizedBondData
from app.providers.moex_http import MoexClient, records
from app.providers.moex_rus30 import RUS30_ISIN, normalize_rus30
from app.services.market_data import MOSCOW

MARKET = "/engines/stock/markets/bonds/securities"
HISTORY = "/history/engines/stock/markets/bonds"
MAX_QUOTE_LAG = 3
QUOTE_RECHECK = timedelta(minutes=15)
FIXED_COUPON = "Фиксированный с известными купонами"
UNKNOWN_FIXED_COUPON = "Фиксированный с неизвестными купонами"
CANCELED_OFFER_TYPES = frozenset({"Оферта (отменена)", "Оферта (не состоялось)"})
SUPPORTED_BOARDS = frozenset({"TQOB", "TQCB", "TQOY", "TQOD", "TQOE", "TQUD", "TQYD"})


@dataclass(frozen=True, slots=True)
class MoexQuote:
    bond: NormalizedBondData
    lag: int
    fallback_reason: str | None = None


@dataclass(frozen=True, slots=True)
class CashflowValuation:
    payments: list[tuple[date, Decimal]]
    offer_date: date | None


def currency_code(value: str) -> str:
    return "RUB" if value == "SUR" else value


def usd_bond_on_ruble_board(security: dict) -> bool:
    return (
        security.get("BOARDID") == "TQCB"
        and security.get("FACEUNIT") == "USD"
        and currency_code(security.get("CURRENCYID", "")) == "RUB"
    )


def number(value: object, field: str) -> Decimal:
    try:
        result = Decimal(str(value))
        if not result.is_finite():
            raise ValueError("Не конечное число")
        return result
    except (InvalidOperation, ValueError) as error:
        raise IncompleteMarketDataError(f"MOEX: отсутствует корректное число {field}") from error


def normalize_moex_bond(
    security: dict,
    quote: dict,
    description: dict,
    issuer: dict,
    *,
    trade_date: date,
    fetched_at: datetime,
    calculated: dict | None = None,
    historical: bool = False,
    cashflows: CashflowValuation | None = None,
) -> NormalizedBondData:
    """Одинаковая нормализация для прямого адаптера и экспорта CSV."""
    isin = validate_isin(security["ISIN"])
    if description.get("ISIN") != isin or issuer.get("isin") != isin:
        raise IncompleteMarketDataError("MOEX: не совпадает ISIN инструмента")
    if quote.get("SECID") != security["SECID"] or quote.get("BOARDID") != security["BOARDID"]:
        raise IncompleteMarketDataError("MOEX: котировка другого инструмента или режима торгов")
    if (
        date.fromisoformat(quote["TRADEDATE"] if historical else quote["SYSTIME"][:10])
        != trade_date
        or not quote.get("NUMTRADES")
        or quote["NUMTRADES"] <= 0
    ):
        raise StaleMarketDataError("MOEX: нет сделок на подтверждённую дату торгов")
    currency = currency_code(security["FACEUNIT"])
    if currency != currency_code(security["CURRENCYID"]):
        raise UnsupportedInstrumentError("Валюты номинала и расчётов различаются")
    frequency_decimal = number(description.get("COUPONFREQUENCY"), "COUPONFREQUENCY")
    if frequency_decimal != frequency_decimal.to_integral_value() or frequency_decimal <= 0:
        raise IncompleteMarketDataError("MOEX: неизвестна частота купонов")
    frequency = int(frequency_decimal)
    floating = "плавающим" in str(security.get("BONDTYPE", "")).lower()
    fixed = security.get("COUPON_DETAILS") == FIXED_COUPON or cashflows is not None
    if not floating and not fixed:
        coupon_details = security.get("COUPON_DETAILS") or security.get("BONDTYPE")
        raise UnsupportedInstrumentError(
            f"Тип купона «{coupon_details or 'не указан'}» не поддерживается"
        )
    price_field = "CLOSE" if historical else "LAST"
    clean_percent = number(quote.get(price_field), price_field)
    if clean_percent <= 0:
        raise IncompleteMarketDataError("MOEX: нет положительной цены последней сделки")
    duration = convexity = risk_date = None
    if floating or cashflows is not None:
        nominal = number(
            security.get("FACEVALUEONSETTLEDATE") or security.get("FACEVALUE"), "FACEVALUE"
        )
        accrued = number(security.get("ACCRUEDINT"), "ACCRUEDINT")
        settlement = None if historical else date.fromisoformat(security["SETTLEDATE"])
        price = nominal * clean_percent / Decimal(100) + accrued
        method = "history CLOSE + ACCINT" if historical else "LAST percent + ACCRUEDINT"
        if cashflows is not None:
            duration, convexity = cashflow_risk(settlement or trade_date, price, cashflows.payments)
            risk_date = trade_date
            horizon = (
                f"к оферте {cashflows.offer_date}"
                if cashflows.offer_date
                else "к погашению после закрытия оферт"
            )
            method = f"{method}; риск {horizon} по выплатам MOEX"
    else:
        if not calculated:
            raise IncompleteMarketDataError("MOEX: нет ответа калькулятора для fixed")
        if (
            calculated.get("SECID") != security["SECID"]
            or currency_code(calculated.get("FACEUNIT", "")) != currency
            or currency_code(calculated.get("COUPONCURRENCYID", "")) != currency
            or calculated.get("TRADEDATE") != trade_date.isoformat()
            or calculated.get("MATDATE") != security.get("MATDATE")
        ):
            raise IncompleteMarketDataError(
                "MOEX: калькулятор вернул другую дату или параметры выпуска"
            )
        if calculated.get("SELLTYPE") != "MATDATE" or calculated.get("OFFERDATE"):
            raise UnsupportedInstrumentError(
                "У бумаги есть оферта, её условия не удалось подтвердить"
            )
        nominal = number(calculated.get("FACEVALUE"), "FACEVALUE")
        accrued = number(calculated.get("ACCINT"), "ACCINT")
        price = number(calculated.get("PRICEWACCINT"), "PRICEWACCINT")
        clean = number(calculated.get("PRICE"), "PRICE")
        if (
            number(calculated.get("PRICEPRC"), "PRICEPRC") != clean_percent
            or nominal != number(security.get("FACEVALUE"), "FACEVALUE")
            or clean != nominal * clean_percent / 100
            or price != clean + accrued
        ):
            raise IncompleteMarketDataError("MOEX: калькулятор использовал другую цену или номинал")
        settlement = date.fromisoformat(calculated["SETTLEDATE"])
        risk_date = trade_date
        origin = "history CLOSE" if historical else "LAST"
        duration = number(calculated.get("MODIFIEDDURATION"), "MODIFIEDDURATION")
        convexity = number(calculated.get("CONVEXITY"), "CONVEXITY")
        method = f"{origin} + yieldscalculator BY_PRICE_TO_MATURITY"
    if settlement is not None and settlement < trade_date:
        raise IncompleteMarketDataError("MOEX: дата расчётов раньше котировки")
    return NormalizedBondData(
        isin=isin,
        source=MarketDataSource.MOEX,
        currency=currency,
        nominal_per_bond=nominal,
        quote_kind=QuoteKind.AMOUNT,
        quote_value=price,
        price_type=PriceType.DIRTY,
        quote_source=f"MOEX ISS {security['BOARDID']}; {method}",
        quote_as_of_date=trade_date,
        fetched_at=fetched_at,
        coupon_type=CouponType.FLOATING if floating else CouponType.FIXED,
        coupon_frequency=frequency,
        modified_duration=duration,
        convexity=convexity,
        risk_as_of_date=risk_date,
        accrued_per_bond=accrued,
        accrued_as_of_date=settlement or trade_date,
        settlement_date=settlement,
        settlement_currency=currency,
        offer_date_used=cashflows.offer_date if cashflows is not None else None,
        board_id=security["BOARDID"],
        provider_instrument_id=security["SECID"],
        issue_name=security.get("SECNAME"),
        issuer_name=issuer.get("emitent_title"),
    )


class MoexBondDataProvider:
    def __init__(self, http: MoexClient, *, clock: Callable[[], datetime] | None = None) -> None:
        self.http = http
        self.clock = clock or (lambda: datetime.now(UTC))
        self._previous_dates: dict[date, list[date]] = {}
        self._payments: dict[tuple[str, date], dict[str, list[dict]]] = {}
        self._cards: dict[str, tuple[dict, dict]] = {}

    async def _load_card(self, isin: str) -> tuple[dict, dict]:
        if isin not in self._cards:
            search = await self.http.get("/securities.json", q=isin, **{"iss.only": "securities"})
            match = next((r for r in records(search, "securities") if r.get("isin") == isin), None)
            if match is None:
                raise InstrumentNotFoundError(f"MOEX не нашла ISIN {isin}")
            card = await self.http.get(f"/securities/{match['secid']}.json")
            description = {r["name"]: r["value"] for r in records(card, "description")}
            if description.get("ISIN") != isin:
                raise IncompleteMarketDataError("MOEX вернула карточку другого инструмента")
            self._cards[isin] = (match, description)
        return self._cards[isin]

    async def get_instrument(self, isin: str) -> dict[str, object]:
        match, description = await self._load_card(validate_isin(isin))
        currency = description.get("FACEUNIT")
        return {
            "isin": isin,
            "source": "moex",
            "issue_name": description.get("NAME") or match.get("name") or match.get("shortname"),
            "issuer_name": match.get("emitent_title"),
            "currency": currency_code(currency) if currency else None,
            "default_quantity": 1,
        }

    async def get_market_context(self) -> tuple[date, datetime]:
        try:
            return await self._get_market_context()
        except (KeyError, IndexError, TypeError, ValueError) as error:
            raise IncompleteMarketDataError(
                "MOEX вернула некорректную дату или расписание рынка"
            ) from error

    async def _get_market_context(self) -> tuple[date, datetime]:
        now = self.clock().astimezone(MOSCOW)
        doc = await self.http.get(MARKET + ".json", **{"iss.only": "dataversion"})
        trade_date = date.fromisoformat(records(doc, "dataversion")[0]["trade_date"])
        if trade_date > now.date():
            raise StaleMarketDataError("MOEX вернула будущую дату торгов")
        valid_until = datetime.combine(now.date() + timedelta(days=1), time(), MOSCOW)
        if trade_date < now.date():
            schedule = await self.http.get("/engines/stock.json")
            daily = next(
                (r for r in records(schedule, "dailytable") if r["date"] == now.date().isoformat()),
                None,
            )
            day = daily or next(
                (r for r in records(schedule, "timetable") if r["week_day"] == now.isoweekday()),
                None,
            )
            if not day:
                raise StaleMarketDataError("MOEX: неизвестно расписание торгов")
            if day["is_work_day"]:
                if not day.get("start_time"):
                    raise StaleMarketDataError("MOEX: неизвестно время начала торгов")
                start = datetime.combine(now.date(), time.fromisoformat(day["start_time"]), MOSCOW)
                valid_until = start if now < start else min(valid_until, now + QUOTE_RECHECK)
        return trade_date, valid_until

    async def get_bond(self, isin: str) -> NormalizedBondData:
        isin = validate_isin(isin)
        try:
            return (await self._get_bond(isin)).bond
        except (KeyError, IndexError, TypeError, ValueError) as error:
            raise IncompleteMarketDataError(f"MOEX вернула неполные данные для {isin}") from error

    async def get_best_quote(self, isin: str, market_date: date) -> MoexQuote:
        try:
            return await self._get_bond(validate_isin(isin), market_date)
        except (KeyError, IndexError, TypeError, ValueError) as error:
            raise IncompleteMarketDataError(f"MOEX вернула неполные данные для {isin}") from error

    async def _completed_dates(self, before: date) -> list[date]:
        if before in self._previous_dates:
            return self._previous_dates[before]
        dates = []
        for offset in range(1, 22):
            day = before - timedelta(days=offset)
            document = await self.http.get(
                HISTORY + "/securities.json",
                date=day.isoformat(),
                limit=1,
                **{"iss.only": "history", "history.columns": "TRADEDATE"},
            )
            if any(row["TRADEDATE"] == day.isoformat() for row in records(document, "history")):
                dates.append(day)
                if len(dates) == MAX_QUOTE_LAG:
                    break
        self._previous_dates[before] = dates
        return dates

    async def _with_price(
        self,
        security,
        quote,
        description,
        issuer,
        trade_date,
        *,
        historical=False,
        usd_reference=None,
    ):
        if security["ISIN"] == RUS30_ISIN and security["BOARDID"] in {"TQCB", "TQOD"}:
            return normalize_rus30(
                security,
                quote,
                issuer,
                trade_date,
                self.clock(),
                historical=historical,
            )
        if usd_bond_on_ruble_board(security):
            return await self._normalize_usd_bond_on_ruble_board(
                security,
                quote,
                usd_reference,
                description,
                issuer,
                trade_date,
                historical=historical,
            )
        calculated = None
        cashflows = None
        floating = "плавающим" in str(security.get("BONDTYPE", "")).lower()
        maturity = date.fromisoformat(security["MATDATE"])
        offer_dates = {
            date.fromisoformat(value)
            for field in ("PUTOPTIONDATE", "BUYBACKDATE", "OFFERDATE")
            if (value := security.get(field)) not in (None, "", "0000-00-00", maturity.isoformat())
        }
        put = security.get("PUTOPTIONDATE")
        if put in (None, "", "0000-00-00"):
            put = None
        put_subtype = security.get("BONDSUBTYPE") == "До оферты (put)"
        if put_subtype and not offer_dates:
            raise IncompleteMarketDataError("MOEX не указала дату ближайшей оферты put")
        if put_subtype and not put:
            put = min(offer_dates).isoformat()
        call = security.get("CALLOPTIONDATE")
        if call not in (None, "", "0000-00-00") and (not put or call <= put):
            raise UnsupportedInstrumentError(
                "Выпуск предусматривает более ранний досрочный выкуп эмитентом"
            )
        if offer_dates:
            if floating or security.get("COUPON_DETAILS") not in (
                FIXED_COUPON,
                UNKNOWN_FIXED_COUPON,
            ):
                raise UnsupportedInstrumentError(
                    "Для этой бумаги требуется отдельная методика расчёта к оферте"
                )
            settlement = trade_date if historical else date.fromisoformat(security["SETTLEDATE"])
            cashflows = await self._cashflows_with_offer(
                security, trade_date, settlement, maturity, offer_dates, put
            )
        else:
            if security.get("BONDTYPE") == "Амортизируемая облигация":
                await self._validate_amortizing_schedule(security, issuer["isin"], trade_date)
                security = {**security, "COUPON_DETAILS": FIXED_COUPON}
            if not floating and security.get("COUPON_DETAILS") == FIXED_COUPON:
                result = await self.http.get(
                    "/apps/bondization/yieldscalculator",
                    secid=security["SECID"],
                    tradedate=trade_date.isoformat(),
                    calc_method="BY_PRICE_TO_MATURITY",
                    calc_value=quote["CLOSE" if historical else "LAST"],
                )
                calculated = result.get("calculated")
                calculator_offer = calculated.get("OFFERDATE") if calculated else None
                if calculator_offer and calculator_offer != "0000-00-00":
                    settlement = (
                        trade_date if historical else date.fromisoformat(security["SETTLEDATE"])
                    )
                    cashflows = await self._cashflows_with_offer(
                        security,
                        trade_date,
                        settlement,
                        maturity,
                        {date.fromisoformat(calculator_offer)},
                        None,
                    )
        return normalize_moex_bond(
            security,
            quote,
            description,
            issuer,
            trade_date=trade_date,
            fetched_at=self.clock(),
            calculated=calculated,
            historical=historical,
            cashflows=cashflows,
        )

    async def _normalize_usd_bond_on_ruble_board(
        self,
        security,
        quote,
        reference,
        description,
        issuer,
        trade_date,
        *,
        historical,
    ) -> NormalizedBondData:
        """Берём процентную цену TQCB и долларовый НКД той же бумаги из TQOD."""
        secid = security["SECID"]
        isin = issuer["isin"]
        quote_date = quote["TRADEDATE"] if historical else quote["SYSTIME"][:10]
        if (
            quote["SECID"] != secid
            or quote["BOARDID"] != "TQCB"
            or quote_date != trade_date.isoformat()
            or (quote.get("NUMTRADES") or 0) <= 0
        ):
            raise StaleMarketDataError("MOEX не подтвердила рублёвую сделку на дату котировки")
        if (
            security.get("COUPON_DETAILS") != FIXED_COUPON
            or security.get("BONDSUBTYPE") != "До погашения"
            or "амортизируем" in str(security.get("BONDTYPE", "")).lower()
        ):
            raise UnsupportedInstrumentError(
                "Для этого выпуска с торгами в RUB нужен отдельный расчёт выплат"
            )

        if (
            not reference
            or reference.get("SECID") != secid
            or reference.get("BOARDID") != "TQOD"
            or reference.get("FACEUNIT") != "USD"
            or reference.get("CURRENCYID") != "USD"
            or reference.get("MATDATE") != security["MATDATE"]
        ):
            raise IncompleteMarketDataError(
                "MOEX не вернула сопоставимый НКД из долларового режима TQOD"
            )
        if historical:
            if reference.get("TRADEDATE") != quote_date or reference.get("TRADINGSESSION") != 3:
                raise IncompleteMarketDataError("Архивный НКД в USD относится к другой дате")
            settlement = None
            accrual_date = trade_date
            nominal = number(security["FACEVALUE"], "FACEVALUE")
            usd_nominal = number(reference["FACEVALUE"], "FACEVALUE USD")
            accrued = number(reference.get("ACCINT"), "ACCINT USD")
        else:
            if reference.get("SETTLEDATE") != security["SETTLEDATE"]:
                raise IncompleteMarketDataError(
                    "Даты денежных расчётов рублёвого и долларового режимов различаются"
                )
            settlement = date.fromisoformat(security["SETTLEDATE"])
            accrual_date = settlement
            nominal = number(security["FACEVALUEONSETTLEDATE"], "FACEVALUEONSETTLEDATE")
            usd_nominal = number(reference["FACEVALUEONSETTLEDATE"], "FACEVALUEONSETTLEDATE USD")
            accrued = number(reference.get("ACCRUEDINT"), "ACCRUEDINT USD")
        if nominal != usd_nominal or nominal <= 0 or accrued < 0 or accrual_date < trade_date:
            raise IncompleteMarketDataError(
                "Долларовый номинал или НКД не согласован с рублёвой котировкой"
            )

        schedule = await self._payment_schedule(secid, accrual_date)
        maturity = date.fromisoformat(security["MATDATE"])
        payments = self._usd_bullet_cashflows(
            schedule, secid, isin, accrual_date, maturity, nominal
        )
        frequency = number(description.get("COUPONFREQUENCY"), "COUPONFREQUENCY")
        if frequency <= 0 or frequency != frequency.to_integral_value():
            raise IncompleteMarketDataError("MOEX: неизвестна частота купонов")
        field = "CLOSE" if historical else "LAST"
        percent = number(quote[field], field)
        if percent <= 0:
            raise IncompleteMarketDataError("MOEX не вернула положительную котировку")
        duration, convexity = cashflow_risk(
            accrual_date, nominal * percent / 100 + accrued, payments
        )
        return NormalizedBondData(
            isin=isin,
            source=MarketDataSource.MOEX,
            currency="USD",
            settlement_currency="RUB",
            nominal_per_bond=nominal,
            quote_kind=QuoteKind.PERCENT,
            quote_value=percent,
            price_type=PriceType.CLEAN,
            quote_source=f"MOEX ISS TQCB {field}; НКД TQOD в USD; выплаты MOEX",
            quote_as_of_date=trade_date,
            fetched_at=self.clock(),
            coupon_type=CouponType.FIXED,
            accrued_per_bond=accrued,
            accrued_as_of_date=accrual_date,
            settlement_date=settlement,
            coupon_frequency=int(frequency),
            modified_duration=duration,
            convexity=convexity,
            risk_as_of_date=trade_date,
            board_id="TQCB",
            provider_instrument_id=secid,
            issue_name=security.get("SECNAME") or issuer.get("name"),
            issuer_name=issuer.get("emitent_title"),
        )

    @staticmethod
    def _usd_bullet_cashflows(schedule, secid, isin, accrual_date, maturity, nominal):
        principal = schedule["amortizations"]
        coupons = sorted(schedule["coupons"], key=lambda row: row["coupondate"])
        if schedule["offers"] or len(principal) != 1 or not coupons:
            raise IncompleteMarketDataError(
                "MOEX не подтвердила единое погашение и полный график купонов"
            )
        if any(
            (row.get("secid"), row.get("isin"), row.get("faceunit")) != (secid, isin, "USD")
            for row in coupons + principal
        ):
            raise IncompleteMarketDataError(
                "В графике MOEX есть выплаты другого выпуска или валюты"
            )
        if (
            principal[0]["amortdate"] != maturity.isoformat()
            or number(principal[0]["value"], "погашение") != nominal
        ):
            raise IncompleteMarketDataError("График погашения MOEX расходится с номиналом")
        payments = [(maturity, nominal)]
        covered_until = accrual_date
        for row in coupons:
            day = date.fromisoformat(row["coupondate"])
            if day <= accrual_date:
                continue
            if (
                not covered_until < day <= maturity
                or date.fromisoformat(row["startdate"]) > covered_until
                or not row.get("recorddate")
                or date.fromisoformat(row["recorddate"]) < accrual_date
            ):
                raise IncompleteMarketDataError(
                    "График купонов неполон или не подтверждено право на купон"
                )
            amount = number(row["value"], "сумма купона в USD")
            if amount < 0:
                raise IncompleteMarketDataError("Публикуемая сумма купона меньше нуля")
            if amount:
                payments.append((day, amount))
            covered_until = day
        if covered_until != maturity:
            raise IncompleteMarketDataError("MOEX не вернула купоны до полного погашения")
        return payments

    async def _payment_schedule(self, secid: str, after: date) -> dict[str, list[dict]]:
        key = (secid, after)
        if key in self._payments:
            return self._payments[key]
        schedule: dict[str, list[dict]] = {
            name: [] for name in ("coupons", "amortizations", "offers")
        }
        page_size = 100
        for start in range(0, 1000, page_size):
            response = await self.http.get(
                f"/securities/{secid}/bondization.json",
                start=start,
                limit=page_size,
                **{"from": after.isoformat(), "iss.only": ",".join(schedule)},
            )
            pages = {name: records(response, name) for name in schedule}
            for name, rows in pages.items():
                schedule[name].extend(rows)
            if all(len(rows) < page_size for rows in pages.values()):
                self._payments[key] = schedule
                return schedule
        raise IncompleteMarketDataError("Не удалось получить полный график выплат MOEX")

    async def _cashflows_with_offer(
        self,
        security: dict,
        quote_date: date,
        settlement: date,
        maturity: date,
        card_dates: set[date],
        put: str | None,
    ) -> CashflowValuation:
        if not quote_date <= settlement < maturity:
            raise StaleMarketDataError("Дата денежных расчётов вне сроков выпуска")
        schedule = await self._payment_schedule(security["SECID"], min(quote_date, *card_dates))
        relevant = {}
        terminal = set()
        today = self.clock().astimezone(MOSCOW).date()
        for row in schedule["offers"]:
            raw_day = row.get("offerdate")
            if raw_day in (None, "", "0000-00-00"):
                if row.get("offertype") == "Оферта/Погашение":
                    continue
                raise IncompleteMarketDataError("В графике MOEX есть оферта без даты выкупа")
            day = date.fromisoformat(raw_day)
            status = row.get("offertype")
            if day == maturity and status == "Оферта/Погашение":
                continue
            self._check_payment_issue(row, security)
            if day < min(today, quote_date) or (
                status in CANCELED_OFFER_TYPES and quote_date == today
            ):
                terminal.add(day)
                continue
            if day in relevant:
                raise IncompleteMarketDataError(
                    "MOEX вернула несколько событий на одну дату оферты"
                )
            relevant[day] = row

        if card_dates - (relevant.keys() | terminal) or terminal.intersection(relevant):
            raise IncompleteMarketDataError("Карточка и календарь MOEX не согласуют даты оферты")

        nominal = number(
            security.get("FACEVALUEONSETTLEDATE") or security.get("FACEVALUE"), "FACEVALUE"
        )
        if relevant:
            horizon = min(relevant)
            offer = relevant[horizon]
            if horizon.isoformat() != put or offer.get("offertype") != "Оферта":
                raise IncompleteMarketDataError(
                    f"MOEX не подтвердила условия ближайшей оферты на {horizon:%d.%m.%Y}"
                )
            if not max(settlement, today) < horizon < maturity:
                raise UnsupportedInstrumentError("Дата выкупа по оферте наступила или уже прошла")
            last_request = offer.get("offerdateend")
            if not last_request:
                raise IncompleteMarketDataError(
                    f"Оферта на {horizon:%d.%m.%Y}: MOEX не указала срок подачи заявок"
                )
            if not max(settlement, today) <= date.fromisoformat(last_request) < horizon:
                raise UnsupportedInstrumentError(
                    "Срок подачи заявок истёк: переход к погашению возможен после даты выкупа"
                )
            if (
                offer.get("price") is None
                or number(offer["facevalue"], "номинал оферты") != nominal
            ):
                raise IncompleteMarketDataError("MOEX не подтвердила цену выкупа и номинал оферты")
            redemption = nominal * number(offer["price"], "цена выкупа") / 100
            if redemption <= 0:
                raise IncompleteMarketDataError("Цена выкупа по оферте должна быть положительной")
            if any(
                settlement < date.fromisoformat(row["amortdate"]) <= horizon
                for row in schedule["amortizations"]
            ):
                raise UnsupportedInstrumentError("До оферты предусмотрено частичное погашение")
            principal = [(horizon, redemption)]
        else:
            if security.get("CALLOPTIONDATE") not in (None, "", "0000-00-00"):
                raise UnsupportedInstrumentError("Осталась возможность досрочного выкупа эмитентом")
            horizon = maturity
            principal = self._remaining_principal(
                schedule["amortizations"], security, settlement, maturity, nominal
            )

        coupons = self._known_coupons(schedule["coupons"], security, settlement, horizon)
        return CashflowValuation(principal + coupons, None if horizon == maturity else horizon)

    @staticmethod
    def _check_payment_issue(row: dict, security: dict) -> None:
        if (
            row.get("isin") != security["ISIN"]
            or row.get("secid") != security["SECID"]
            or currency_code(row.get("faceunit")) != currency_code(security["FACEUNIT"])
        ):
            raise IncompleteMarketDataError("MOEX: выплаты другого выпуска или валюты")

    def _remaining_principal(self, rows, security, settlement, maturity, nominal):
        principal = {}
        for row in rows:
            day = date.fromisoformat(row["amortdate"])
            if day <= settlement:
                continue
            self._check_payment_issue(row, security)
            amount = number(row["value"], "сумма погашения")
            if day > maturity or day in principal or amount <= 0:
                raise IncompleteMarketDataError("MOEX: несогласованный график погашения")
            principal[day] = amount
        if maturity not in principal or sum(principal.values()) != nominal:
            raise IncompleteMarketDataError(
                "MOEX: суммы погашений не совпадают с остатком номинала"
            )
        return list(principal.items())

    def _known_coupons(self, rows, security, settlement, horizon):
        coupons = sorted(rows, key=lambda row: row["coupondate"])
        covered_until = settlement
        payments = []
        for row in coupons:
            day = date.fromisoformat(row["coupondate"])
            if day <= settlement:
                continue
            self._check_payment_issue(row, security)
            if date.fromisoformat(row["startdate"]) > covered_until or day <= covered_until:
                raise IncompleteMarketDataError("MOEX: в графике купонов есть пропуск")
            covered_until = day
            if day > horizon:
                break
            if row.get("value") is None:
                raise IncompleteMarketDataError(f"MOEX не указала сумму купона на {day:%d.%m.%Y}")
            if not row.get("recorddate") or date.fromisoformat(row["recorddate"]) < settlement:
                raise UnsupportedInstrumentError("Не подтверждено право на ближайший купон")
            coupon = number(row["value"], "сумма купона")
            if coupon < 0:
                raise IncompleteMarketDataError("Сумма купона не может быть отрицательной")
            if coupon:
                payments.append((day, coupon))
        if covered_until < horizon or (
            horizon.isoformat() == security["MATDATE"] and covered_until != horizon
        ):
            raise IncompleteMarketDataError("MOEX не подтвердила полный график купонов")
        return payments

    async def _validate_amortizing_schedule(self, security, isin, trade_date):
        secid = security["SECID"]
        maturity = security["MATDATE"]
        currency = currency_code(security["FACEUNIT"])
        document = await self._payment_schedule(secid, trade_date)
        coupons = document["coupons"]
        amortizations = document["amortizations"]
        missing_coupons = sum(row.get("value") is None for row in coupons)
        if missing_coupons:
            raise IncompleteMarketDataError(
                f"MOEX не указала суммы {missing_coupons} из {len(coupons)} будущих купонов"
            )
        if (
            not coupons
            or not amortizations
            or document["offers"]
            or max(row["coupondate"] for row in coupons) != maturity
            or max(row["amortdate"] for row in amortizations) != maturity
            or any(
                row["isin"] != isin
                or row["secid"] != secid
                or currency_code(row["faceunit"]) != currency
                for row in coupons + amortizations
            )
            or any(number(row["value"], "coupon value") < 0 for row in coupons)
            or sum(number(row["value"], "amortization value") for row in amortizations)
            != number(security["FACEVALUE"], "FACEVALUE")
        ):
            raise UnsupportedInstrumentError(
                "MOEX: неполный или несогласованный график амортизации"
            )

    async def _get_bond(self, isin: str, market_date: date | None = None) -> MoexQuote:
        issuer, description = await self._load_card(isin)
        if "структурн" in str(description.get("BOND_TYPE", "")).lower():
            raise UnsupportedInstrumentError(
                "Структурная облигация: для DV01 нужна модель выплат по условиям выпуска"
            )
        secid = issuer["secid"]
        doc = await self.http.get(f"{MARKET}/{secid}.json")
        trade_date = date.fromisoformat(records(doc, "dataversion")[0]["trade_date"])
        reference_date = market_date or trade_date
        quotes = {r["BOARDID"]: r for r in records(doc, "marketdata")}
        boards = [s for s in records(doc, "securities") if s.get("ISIN") == isin]
        supported = [s for s in boards if s["BOARDID"] in SUPPORTED_BOARDS]
        usd_reference = next((row for row in boards if row["BOARDID"] == "TQOD"), None)
        candidates = [
            s
            for s in supported
            if (
                currency_code(s["FACEUNIT"]) == currency_code(s["CURRENCYID"])
                or usd_bond_on_ruble_board(s)
            )
        ]
        candidates.sort(
            key=lambda s: number(quotes.get(s["BOARDID"], {}).get("VALTODAY") or 0, "VALTODAY"),
            reverse=True,
        )
        if not candidates:
            if supported:
                raise UnsupportedInstrumentError(
                    "Валюта номинала отличается от валюты расчётов в доступных режимах"
                )
            raise UnsupportedInstrumentError(
                "MOEX не вернула данные в поддерживаемых биржевых режимах"
            )

        current_error = None
        for security in candidates if trade_date == reference_date else ():
            quote = quotes.get(security["BOARDID"], {})
            if quote.get("LAST") is None or not quote.get("NUMTRADES"):
                continue
            try:
                return MoexQuote(
                    await self._with_price(
                        security,
                        quote,
                        description,
                        issuer,
                        trade_date,
                        usd_reference=usd_reference,
                    ),
                    0,
                )
            except (
                IncompleteMarketDataError,
                StaleMarketDataError,
                UnsupportedInstrumentError,
                KeyError,
                TypeError,
                ValueError,
            ) as error:
                current_error = error

        if market_date is not None:
            reason = "incomplete" if current_error else "no_trade"
            previous = await self._completed_dates(reference_date)
            days = [reference_date, *previous]
            by_board = {security["BOARDID"]: security for security in candidates}
            history = await self.http.get(
                HISTORY + f"/securities/{secid}.json",
                **{
                    "from": days[-1].isoformat(),
                    "till": reference_date.isoformat(),
                    "iss.only": "history",
                },
            )
            rows = records(history, "history")
            usd_history = {
                r["TRADEDATE"]: r
                for r in rows
                if (r.get("BOARDID") == "TQOD" and r.get("TRADINGSESSION") == 3)
            }
            for lag, day in enumerate(days):
                for board, current in by_board.items():
                    daily = next(
                        (
                            r
                            for r in rows
                            if r.get("BOARDID") == board
                            and r.get("TRADINGSESSION") == 3
                            and r.get("SECID") == secid
                            and r.get("TRADEDATE") == day.isoformat()
                            and r.get("LASTTRADEDATE") == day.isoformat()
                            and r.get("CLOSE") is not None
                            and (r.get("NUMTRADES") or 0) > 0
                        ),
                        None,
                    )
                    if daily is None:
                        continue
                    security = {
                        **current,
                        **daily,
                        "FACEVALUEONSETTLEDATE": None,
                        "ACCRUEDINT": daily.get("ACCINT"),
                    }
                    try:
                        if (
                            currency_code(daily["FACEUNIT"]) != currency_code(current["FACEUNIT"])
                            or number(daily["FACEVALUE"], "FACEVALUE")
                            != number(current["FACEVALUE"], "FACEVALUE")
                            or daily["MATDATE"] != current["MATDATE"]
                            or date.fromisoformat(daily["MATDATE"])
                            <= self.clock().astimezone(MOSCOW).date()
                        ):
                            continue
                        bond = await self._with_price(
                            security,
                            daily,
                            description,
                            issuer,
                            day,
                            historical=True,
                            usd_reference=usd_history.get(day.isoformat()),
                        )
                        return MoexQuote(bond, lag, reason)
                    except (
                        IncompleteMarketDataError,
                        StaleMarketDataError,
                        UnsupportedInstrumentError,
                        KeyError,
                        TypeError,
                        ValueError,
                    ) as error:
                        current_error = error
            if current_error:
                raise IncompleteMarketDataError(
                    f"{isin}: неполные данные для расчёта ({current_error})"
                )
            if len(supported) > len(candidates):
                raise IncompleteMarketDataError(
                    "Нет пригодной цены за четыре торговые даты в поддерживаемых режимах. "
                    "В остальных режимах сочетание валют номинала и расчётов не поддерживается"
                )
            raise IncompleteMarketDataError(
                "Нет пригодной цены сделки за четыре проверяемые торговые даты"
            )
        if current_error:
            raise current_error
        raise IncompleteMarketDataError(
            f"MOEX: нет пригодной котировки в поддерживаемом режиме для {isin}"
        )
