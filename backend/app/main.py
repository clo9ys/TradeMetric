import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from app.api.errors import register_error_handlers
from app.api.routes import admin, auth, calculations, currencies, health, instruments
from app.config import get_settings
from app.db.engine import DatabaseManager
from app.providers.cbr import CBRRateAdapter
from app.providers.moex_http import MoexClient, moex_ssl_context
from app.services.fx_cache import DailyFXService


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    logging.basicConfig(level=logging.INFO)
    app.state.db = DatabaseManager(settings.database_url)
    async with (
        httpx.AsyncClient(
            verify=moex_ssl_context(), timeout=settings.provider_timeout_seconds
        ) as moex,
        httpx.AsyncClient(timeout=settings.provider_timeout_seconds) as cbr,
    ):
        app.state.moex_http = MoexClient(moex)
        app.state.fx = DailyFXService(
            app.state.db.session_factory,
            CBRRateAdapter(client=cbr),
            app.state.db.fetch_coordinator,
        )
        try:
            yield
        finally:
            await app.state.db.dispose()


def create_app() -> FastAPI:
    app = FastAPI(title="TradeMetric", lifespan=lifespan)
    register_error_handlers(app)
    app.include_router(auth.router)
    app.include_router(health.router)
    app.include_router(admin.router)

    app.include_router(calculations.router)
    app.include_router(instruments.router)
    app.include_router(currencies.router)
    if get_settings().demo_mode:
        from app.api.routes import demo

        app.include_router(demo.router)
    return app


app = create_app()
