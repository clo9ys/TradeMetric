from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
from fastapi import FastAPI

from app.api.deps import get_current_session, get_market_data_service
from app.api.errors import register_error_handlers
from app.api.routes.instruments import router
from app.domain.errors import IncompleteMarketDataError, InstrumentNotFoundError
from app.services.moex_cache import MoexMarketDataService


async def test_found_instrument_keeps_card_when_price_cannot_be_used():
    isin = "RU000A0ZZV86"
    card = {
        "isin": isin,
        "issue_name": "Ипотечный агент",
        "issuer_name": "ДОМ.РФ",
        "currency": "RUB",
    }
    market = MoexMarketDataService(
        None, SimpleNamespace(get_instrument=AsyncMock(return_value=card)), None
    )
    market.resolve_snapshots = AsyncMock(
        side_effect=IncompleteMarketDataError("Неизвестны суммы купонов")
    )
    app = FastAPI()
    app.include_router(router)
    register_error_handlers(app)
    app.dependency_overrides[get_market_data_service] = lambda: market
    app.dependency_overrides[get_current_session] = lambda: object()

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get(f"/api/instruments/{isin}")
        market.resolve_snapshots.side_effect = InstrumentNotFoundError("Нет такого ISIN")
        missing = await client.get(f"/api/instruments/{isin}")

    assert response.status_code == 200
    assert response.json() == {**card, "calculation_issue": "Неизвестны суммы купонов"}
    assert missing.status_code == 400
    market.provider.get_instrument.assert_awaited_once_with(isin)
