import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from time import perf_counter
from typing import TYPE_CHECKING
from xml.etree import ElementTree

import httpx

from app.domain.errors import FXRateUnavailableError
from app.domain.market_data import CURRENCY_PATTERN
from app.providers.fx import FXRate
from app.providers.http import provider_client

if TYPE_CHECKING:
    from app.config import Settings

CBR_DAILY_URL = "https://www.cbr.ru/scripts/XML_daily.asp"
logger = logging.getLogger(__name__)


class CBRRateAdapter:
    """Получает официальный курс валюты из XML-сервиса Банка России"""

    def __init__(
        self,
        *,
        timeout_seconds: float = 10.0,
        client: httpx.AsyncClient | None = None,
        url: str = CBR_DAILY_URL,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._timeout_seconds = timeout_seconds
        self._client = client
        self._url = url
        self._clock = clock or (lambda: datetime.now(UTC))
        self.request_count = 0

    @classmethod
    def from_settings(cls, settings: "Settings") -> "CBRRateAdapter":
        """Создаёт адаптер с таймаутом из настроек"""
        return cls(timeout_seconds=settings.provider_timeout_seconds)

    async def _get_daily_document(self, calculation_date: date) -> tuple[ElementTree.Element, date]:
        if type(calculation_date) is not date:
            raise FXRateUnavailableError("Не указана дата расчёта курса")
        try:
            async with provider_client(self._client, self._timeout_seconds) as client:
                for attempt in range(3):
                    self.request_count += 1
                    logger.info(
                        "provider_request source=CBR date=%s attempt=%s",
                        calculation_date,
                        attempt + 1,
                    )
                    try:
                        started = perf_counter()
                        response = await client.get(
                            self._url,
                            params={"date_req": calculation_date.strftime("%d/%m/%Y")},
                        )
                        logger.info(
                            "provider_response source=CBR date=%s status=%s duration_ms=%.1f",
                            calculation_date,
                            response.status_code,
                            (perf_counter() - started) * 1000,
                        )
                        if (
                            response.status_code == 429 or response.status_code >= 500
                        ) and attempt < 2:
                            await asyncio.sleep(0.2 * (attempt + 1))
                            continue
                        response.raise_for_status()
                        break
                    except (httpx.TimeoutException, httpx.NetworkError):
                        if attempt == 2:
                            raise
                        await asyncio.sleep(0.2 * (attempt + 1))
        except httpx.HTTPError as error:
            raise FXRateUnavailableError("Банк России не ответил на запрос курса") from error

        try:
            # данные из XML превращаем в структуру, по которой можно искать данные
            root = ElementTree.fromstring(response.content)
            if root.tag != "ValCurs":
                raise ValueError("Некорректный документ курсов")
            effective_date = datetime.strptime(root.attrib["Date"], "%d.%m.%Y").date()
            if effective_date > calculation_date:
                raise ValueError("Курс начал действовать позже даты расчёта")
            return root, effective_date
        except (ElementTree.ParseError, KeyError, ValueError) as error:
            raise FXRateUnavailableError("Банк России вернул некорректный курс") from error

    @staticmethod
    def _parse_rate(item: ElementTree.Element) -> Decimal:
        nominal = Decimal(item.findtext("Nominal", "").replace(",", "."))
        value = Decimal(item.findtext("Value", "").replace(",", "."))
        if (
            not nominal.is_finite()
            or nominal <= 0
            or nominal != nominal.to_integral_value()
            or not value.is_finite()
            or value <= 0
        ):
            raise ValueError("Некорректные Value или Nominal")
        rate = value / nominal
        if not rate.is_finite() or rate <= 0:
            raise ValueError("Некорректный курс")
        return rate

    async def get_currencies(self, calculation_date: date) -> list[str]:
        root, _ = await self._get_daily_document(calculation_date)
        currencies = {"RUB"}
        for item in root.findall("Valute"):
            code = item.findtext("CharCode", "")
            if not CURRENCY_PATTERN.fullmatch(code):
                continue
            try:
                self._parse_rate(item)
            except (ValueError, InvalidOperation, ZeroDivisionError):
                continue
            currencies.add(code)
        preferred = [code for code in ("RUB", "USD", "EUR", "CNY") if code in currencies]
        return preferred + sorted(currencies.difference(preferred))

    async def get_daily_rates(self, calculation_date: date) -> dict[str, FXRate]:
        """Один XML → весь набор. Ошибка записи не публикует частичный набор."""
        root, effective_date = await self._get_daily_document(calculation_date)
        fetched_at = self._clock()
        rates = {}
        try:
            for item in root.findall("Valute"):
                code = item.findtext("CharCode", "")
                if not CURRENCY_PATTERN.fullmatch(code) or code == "RUB" or code in rates:
                    raise ValueError("Некорректный или повторный код валюты")
                rate = FXRate(self._parse_rate(item), effective_date, "CBR", code, fetched_at)
                rate.validate_for(code, calculation_date)
                rates[code] = rate
            if not rates:
                raise ValueError("Пустой документ")
        except (ValueError, InvalidOperation, ZeroDivisionError) as error:
            raise FXRateUnavailableError(
                "ЦБ вернул неполный или некорректный набор курсов"
            ) from error
        return rates

    async def get_rate(self, currency: str, calculation_date: date) -> FXRate:
        """Возвращает курс за одну единицу валюты, действующий на дату расчёта"""
        if not isinstance(currency, str) or not CURRENCY_PATTERN.fullmatch(currency):
            raise FXRateUnavailableError("Валюта должна быть кодом ISO 4217")
        if type(calculation_date) is not date:
            raise FXRateUnavailableError("Не указана дата расчёта курса")
        if currency == "RUB":
            return FXRate(Decimal(1), calculation_date, "RUB", currency, self._clock())

        root, effective_date = await self._get_daily_document(calculation_date)
        try:
            for item in root.findall("Valute"):
                if item.findtext("CharCode") != currency:
                    continue
                rate = self._parse_rate(item)
                result = FXRate(rate, effective_date, "CBR", currency, self._clock())
                result.validate_for(currency, calculation_date)
                return result
        except (
            ElementTree.ParseError,
            KeyError,
            ValueError,
            InvalidOperation,
            ZeroDivisionError,
        ) as error:
            raise FXRateUnavailableError("Банк России вернул некорректный курс") from error
        raise FXRateUnavailableError(f"Банк России не опубликовал курс {currency}")
