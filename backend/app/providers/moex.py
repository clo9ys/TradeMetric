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
SUPPORTED_BOARDS = frozenset({"TQOB", "TQCB", "TQOY", "TQOD", "TQOE", "TQUD", "TQYD"})


@dataclass(frozen=True, slots=True)
class MoexQuote:
    bond: NormalizedBondData
    lag: int
    fallback_reason: str | None = None


def currency_code(value: str) -> str:
    return "RUB" if value == "SUR" else value


def is_floating_coupon(security: dict) -> bool:
    return "плавающим" in str(security.get("BONDTYPE", "")).lower()


def is_fixed_coupon(security: dict) -> bool:
    return (
        security.get("COUPON_DETAILS") in (FIXED_COUPON, UNKNOWN_FIXED_COUPON)
        or security.get("BONDTYPE") == "Амортизируемая облигация"
    )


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
    floating = is_floating_coupon(security)
    if not floating and not is_fixed_coupon(security):
        coupon_details = security.get("COUPON_DETAILS") or security.get("BONDTYPE")
        raise UnsupportedInstrumentError(
            f"Тип купона «{coupon_details or 'не указан'}» не поддерживается"
        )
    price_field = "CLOSE" if historical else "LAST"
    clean_percent = number(quote.get(price_field), price_field)
    if clean_percent <= 0:
        raise IncompleteMarketDataError("MOEX: нет положительной цены последней сделки")
    duration = convexity = risk_date = None
    if floating:
        nominal = number(
            security.get("FACEVALUEONSETTLEDATE") or security.get("FACEVALUE"), "FACEVALUE"
        )
        accrued = number(security.get("ACCRUEDINT"), "ACCRUEDINT")
        settlement = None if historical else date.fromisoformat(security["SETTLEDATE"])
        price = nominal * clean_percent / Decimal(100) + accrued
        method = "history CLOSE + ACCINT" if historical else "LAST percent + ACCRUEDINT"
    else:
        if (
            not calculated
            or calculated.get("MODIFIEDDURATION") is None
            or calculated.get("CONVEXITY") is None
        ):
            raise IncompleteMarketDataError("MOEX не вернула дюрацию и выпуклость для расчёта")
        if (
            calculated.get("SECID") != security["SECID"]
            or currency_code(calculated.get("FACEUNIT", "")) != currency
            or currency_code(calculated.get("COUPONCURRENCYID", "")) != currency
            or calculated.get("TRADEDATE") != trade_date.isoformat()
        ):
            raise IncompleteMarketDataError(
                "MOEX: калькулятор вернул другую дату или параметры выпуска"
            )
        if calculated.get("SELLTYPE") != "MATDATE":
            raise IncompleteMarketDataError("MOEX не вернула согласованные параметры риска")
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
        if not is_floating_coupon(security) and is_fixed_coupon(security):
            result = await self.http.get(
                "/apps/bondization/yieldscalculator",
                secid=security["SECID"],
                tradedate=trade_date.isoformat(),
                calc_method="BY_PRICE_TO_MATURITY",
                calc_value=quote["CLOSE" if historical else "LAST"],
            )
            calculated = result.get("calculated")

        return normalize_moex_bond(
            security,
            quote,
            description,
            issuer,
            trade_date=trade_date,
            fetched_at=self.clock(),
            calculated=calculated,
            historical=historical,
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
            security.get("COUPON_DETAILS") not in (FIXED_COUPON, UNKNOWN_FIXED_COUPON)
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
        if len(principal) != 1 or not coupons:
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
        schedule: dict[str, list[dict]] = {"coupons": [], "amortizations": []}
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
        if not candidates:
            if supported:
                raise UnsupportedInstrumentError(
                    "Валюта номинала отличается от валюты расчётов в доступных режимах"
                )
            raise UnsupportedInstrumentError(
                "MOEX не вернула данные в поддерживаемых биржевых режимах"
            )
        other_currency_available = len(supported) > len(candidates)
        candidates.sort(
            key=lambda s: number(quotes.get(s["BOARDID"], {}).get("VALTODAY") or 0, "VALTODAY"),
            reverse=True,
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
            ) as error:
                current_error = error
            except (KeyError, TypeError, ValueError):
                current_error = IncompleteMarketDataError(
                    "MOEX вернула некорректные даты или параметры выпуска"
                )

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
                        if currency_code(daily["FACEUNIT"]) != currency_code(
                            current["FACEUNIT"]
                        ) or number(daily["FACEVALUE"], "FACEVALUE") != number(
                            current["FACEVALUE"], "FACEVALUE"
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
                    ) as error:
                        current_error = error
                    except (KeyError, TypeError, ValueError):
                        if current_error is None:
                            current_error = IncompleteMarketDataError(
                                "MOEX вернула некорректные даты или параметры выпуска"
                            )
            if current_error:
                raise IncompleteMarketDataError(
                    f"{isin}: неполные данные для расчёта ({current_error})"
                )
            if other_currency_available:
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
