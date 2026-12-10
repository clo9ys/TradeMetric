from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI

from app.api.deps import get_auth_service, get_current_session, get_daily_fx_service
from app.api.errors import register_error_handlers
from app.api.routes.currencies import router
from app.domain.errors import FXRateUnavailableError
from app.services.fx_cache import DailyFXService


@pytest.mark.asyncio
@pytest.mark.parametrize("available", [True, False])
async def test_historical_display_never_fetches_current_provider_data(available):
    provider = SimpleNamespace(get_daily_rates=AsyncMock())
    service = DailyFXService(None, provider, None, clock=lambda: datetime(2026, 12, 10, 12, tzinfo=UTC))
    stored = {"USD": object()} if available else None
    service._read_batch = AsyncMock(return_value=stored)
    if available:
        assert await service.get_display_snapshots(date(2026, 12, 9)) is stored
    else:
        with pytest.raises(FXRateUnavailableError, match="нет сохранённого"):
            await service.get_display_snapshots(date(2026, 12, 9))
    provider.get_daily_rates.assert_not_awaited()


@pytest.mark.asyncio
async def test_display_today_reuses_daily_service_and_rejects_future():
    service = DailyFXService(None, None, None, clock=lambda: datetime(2026, 12, 10, 12, tzinfo=UTC))
    service.get_daily_snapshots = AsyncMock(return_value={"USD": object()})
    assert "USD" in await service.get_display_snapshots(date(2026, 12, 10))
    service.get_daily_snapshots.assert_awaited_once_with(date(2026, 12, 10))
    with pytest.raises(FXRateUnavailableError, match="будущую"):
        await service.get_display_snapshots(date(2026, 12, 11))


@pytest.mark.asyncio
@pytest.mark.parametrize("unavailable", [False, True])
async def test_display_rates_endpoint_returns_decimal_strings_and_provenance(unavailable):
    row = SimpleNamespace(rub_per_unit=Decimal("12.3507"), effective_date=date(2026, 12, 9), fetched_at=datetime(2026, 12, 10, 1, tzinfo=UTC))
    adapter = SimpleNamespace(get_display_snapshots=AsyncMock(return_value={"CNY": row}))
    if unavailable:
        adapter.get_display_snapshots.side_effect = FXRateUnavailableError("Нет сохранённого набора")
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_session] = lambda: object()
    app.dependency_overrides[get_daily_fx_service] = lambda: adapter
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/currencies/rates?requested_date=2026-12-10")
    assert response.status_code == (503 if unavailable else 200)
    if not unavailable:
        assert response.json()["rates"] == {"RUB": "1", "CNY": "12.3507"}
        assert response.json()["effective_date"] == "2026-12-09"
        assert response.json()["requested_date"] == "2026-12-10"
        assert response.json()["source"] == "CBR"
    adapter.get_display_snapshots.assert_awaited_once_with(date(2026, 12, 10))


@pytest.mark.asyncio
async def test_display_rates_require_authentication():
    app = FastAPI()
    app.include_router(router)
    register_error_handlers(app)
    app.dependency_overrides[get_auth_service] = lambda: object()
    app.dependency_overrides[get_daily_fx_service] = lambda: object()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/currencies/rates")
    assert response.status_code == 401
