class DomainError(Exception):
    """Ошибка, которую сервис может преобразовать в понятный ответ API"""


class InvalidISINError(DomainError):
    """ISIN не соответствует формату или контрольной цифре"""


class InvalidQuantityError(DomainError):
    """Количество облигаций не является допустимым целым числом"""


class InvalidCalculationError(DomainError):
    """Набор строк расчёта некорректен"""


class QuoteConfirmationRequired(DomainError):
    def __init__(self, quotes: list[dict[str, object]]):
        super().__init__("Проверьте даты котировок перед сохранением расчёта")
        self.quotes = quotes


class MarketDataError(DomainError):
    """Не удалось получить пригодные рыночные данные"""


class PortfolioMarketDataError(MarketDataError):
    def __init__(self, errors: dict[str, MarketDataError]):
        super().__init__("Для части позиций расчёт недоступен. Проверьте сообщения в строках.")
        self.errors = errors


class InstrumentNotFoundError(MarketDataError):
    """Поставщик не знает указанный ISIN"""


class UnsupportedInstrumentError(MarketDataError):
    """Инструмент найден, но не поддерживается принятой методикой."""


class ProviderUnavailableError(MarketDataError):
    """Поставщик не ответил или вернул техническую ошибку"""


class IncompleteMarketDataError(MarketDataError):
    """В ответе нет обязательного для расчёта параметра"""


class StaleMarketDataError(MarketDataError):
    """Данные не удовлетворяют принятому правилу свежести"""


class FXRateUnavailableError(DomainError):
    """Не найден действующий курс валюты на дату расчёта"""
