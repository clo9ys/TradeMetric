import uuid
from datetime import date

from pydantic import BaseModel, Field, StrictInt


class CalculationTradeInput(BaseModel):
    client_trade_id: uuid.UUID = Field(default_factory=uuid.uuid4)
    isin: str
    quantity: StrictInt


class CalculationInput(BaseModel):
    # MOEX определяет дату на сервере; поле оставлено для совместимости CSV/Cbonds.
    last_trading_date: date | None = None
    confirmed_quote_ids: set[uuid.UUID] = Field(default_factory=set)
    trades: list[CalculationTradeInput] = Field(min_length=1)
