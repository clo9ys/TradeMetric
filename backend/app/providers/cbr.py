from datetime import date, datetime
from decimal import Decimal, InvalidOperation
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


class CBRRateAdapter:
    """Получает официальный курс валюты из XML-сервиса Банка России"""

    def __init__(
        self,
        *,
        timeout_seconds: float = 10.0,
        client: httpx.AsyncClient | None = None,
        url: str = CBR_DAILY_URL,
    ) -> None:
        self._timeout_seconds = timeout_seconds
        self._client = client
        self._url = url

    @classmethod
    def from_settings(cls, settings: "Settings") -> "CBRRateAdapter":
        """Создаёт адаптер с таймаутом из настроек"""
        return cls(timeout_seconds=settings.provider_timeout_seconds)

    async def _get_daily_document(self, calculation_date: date) -> tuple[ElementTree.Element, date]:
        try:
            async with provider_client(self._client, self._timeout_seconds) as client:
                response = await client.get(
                    self._url,
                    params={"date_req": calculation_date.strftime("%d/%m/%Y")},
                )
                response.raise_for_status()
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
        if not nominal.is_finite() or nominal <= 0 or not value.is_finite() or value <= 0:
            raise ValueError("Некорректный курс")
        return value / nominal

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

    async def get_rate(self, currency: str, calculation_date: date) -> FXRate:
        """Возвращает курс за одну единицу валюты, действующий на дату расчёта"""
        if currency == "RUB":
            return FXRate(Decimal(1), calculation_date, "CBR")

        root, effective_date = await self._get_daily_document(calculation_date)
        try:
            for item in root.findall("Valute"):
                if item.findtext("CharCode") != currency:
                    continue
                rate = self._parse_rate(item)
                return FXRate(rate, effective_date, "CBR")
        except (
            ElementTree.ParseError,
            KeyError,
            ValueError,
            InvalidOperation,
            ZeroDivisionError,
        ) as error:
            raise FXRateUnavailableError("Банк России вернул некорректный курс") from error
        raise FXRateUnavailableError(f"Банк России не опубликовал курс {currency}")
