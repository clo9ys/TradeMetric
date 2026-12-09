import httpx
import pytest
from fastapi import FastAPI

from app.api.routes.currencies import router
from app.domain.errors import FXRateUnavailableError
from app.providers.cbr import CBRRateAdapter


@pytest.mark.asyncio
@pytest.mark.parametrize("unavailable", [False, True])
async def test_currency_endpoint_returns_provider_codes_or_retryable_error(
    monkeypatch, unavailable
):
    async def get_currencies(self, calculation_date):
        if unavailable:
            raise FXRateUnavailableError("Provider unavailable")
        return ["RUB", "USD", "EUR", "CNY", "AED"]

    monkeypatch.setattr(CBRRateAdapter, "get_currencies", get_currencies)
    app = FastAPI()
    app.include_router(router)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/api/currencies")
    assert response.status_code == (503 if unavailable else 200)
    if unavailable:
        assert "detail" in response.json()
    else:
        assert response.json() == {"currencies": ["RUB", "USD", "EUR", "CNY", "AED"]}
