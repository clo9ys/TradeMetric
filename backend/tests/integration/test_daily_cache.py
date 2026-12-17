import asyncio
import os
import uuid
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.fetch_coordinator import FetchCoordinator
from app.db.models import (
    Calculation,
    CalculationTrade,
    FXRateBatch,
    FXRateSnapshot,
    InstrumentSnapshot,
    User,
)
from app.db.uow import UnitOfWork
from app.domain.errors import (
    FXRateUnavailableError,
    InstrumentNotFoundError,
    PortfolioMarketDataError,
    QuoteConfirmationRequired,
)
from app.providers.cbr import CBRRateAdapter
from app.providers.moex import MoexBondDataProvider, MoexQuote
from app.providers.moex_http import MoexClient
from app.services.calculation import CalculationService, TradeRequest
from app.services.fx_cache import DailyFXService
from app.services.moex_cache import MoexMarketDataService
from tests.moex_fixture import CNY_ISIN, DAY, NOW, RUB_ISIN, RecordedMoex


class Clock:
    value = NOW

    def __call__(self):
        return self.value


@pytest.fixture
async def daily_db():
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL integration tests")
    admin = create_async_engine(url)
    schema = "daily_test_" + uuid.uuid4().hex
    async with admin.begin() as connection:
        await connection.execute(text(f"CREATE SCHEMA {schema}"))
    engine = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    coordinator = FetchCoordinator(engine)
    try:
        async with engine.begin() as connection:
            config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
            config.attributes["connection"] = connection.sync_connection
            await connection.run_sync(lambda _: command.upgrade(config, "head"))
        async with sessions.begin() as session:
            user = User(email="daily@example.com", password_hash="test-only")
            session.add(user)
        yield sessions, coordinator, user.id, engine
    finally:
        await coordinator.dispose()
        await engine.dispose()
        async with admin.begin() as connection:
            await connection.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        await admin.dispose()


@pytest.fixture
async def cached_services(daily_db):
    sessions, coordinator, user_id, engine = daily_db
    clock = Clock()
    moex = RecordedMoex()
    cbr_calls = []

    def cbr_response(request):
        cbr_calls.append(request)
        return httpx.Response(
            200,
            content=(
                f'<ValCurs Date="{DAY:%d.%m.%Y}">'
                "<Valute><CharCode>CNY</CharCode><Nominal>10</Nominal><Value>110,0000</Value></Valute>"
                "<Valute><CharCode>USD</CharCode><Nominal>1</Nominal><Value>80,5000</Value></Valute>"
                "</ValCurs>"
            ).encode(),
        )

    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(moex)) as mclient,
        httpx.AsyncClient(transport=httpx.MockTransport(cbr_response)) as cclient,
    ):
        provider = MoexBondDataProvider(MoexClient(mclient), clock=clock)
        market = MoexMarketDataService(sessions, provider, coordinator, clock=clock)
        fx = DailyFXService(
            sessions, CBRRateAdapter(client=cclient, clock=clock), coordinator, clock=clock
        )
        service = CalculationService(UnitOfWork(sessions), market, fx_cache=fx, clock=clock)
        yield service, market, fx, moex, cbr_calls, clock


async def count(sessions, model):
    async with sessions() as session:
        return await session.scalar(select(func.count()).select_from(model))


async def test_new_calculation_refreshes_snapshot_with_legacy_horizon(daily_db, cached_services):
    sessions, _, user_id, _ = daily_db
    service, _, _, moex, _, _ = cached_services
    trades = [TradeRequest(uuid.uuid4(), RUB_ISIN, 1)]
    previous = await service.calculate(user_id, trades)
    old_id = previous.trades[0].snapshot_id
    async with sessions.begin() as session:
        await session.execute(
            update(InstrumentSnapshot)
            .where(InstrumentSnapshot.id == old_id)
            .values(offer_date_used=DAY + timedelta(days=30))
        )
    calls = len(moex.calls)
    current = await service.calculate(user_id, trades)
    assert current.trades[0].snapshot_id != old_id
    assert len(moex.calls) > calls
    async with UnitOfWork(sessions) as uow:
        saved = await uow.calculations.get_for_user(previous.id, user_id)
        assert saved.trades[0].snapshot_id == old_id


async def test_older_snapshot_requires_confirmation_and_refreshes_after_fifteen_minutes(
    daily_db, cached_services, monkeypatch
):
    sessions, _, user_id, _ = daily_db
    service, market, _, _, _, clock = cached_services
    current = await market.provider.get_bond(RUB_ISIN)
    older_day = DAY - timedelta(days=2)
    historical = replace(
        current,
        quote_as_of_date=older_day,
        risk_as_of_date=older_day,
        settlement_date=older_day,
        accrued_as_of_date=older_day,
    )
    calls = []

    async def best_quote(isin, market_date):
        calls.append((isin, market_date))
        return (
            MoexQuote(historical, 2, "no_trade")
            if len(calls) == 1
            else MoexQuote(replace(current, fetched_at=clock()), 0)
        )

    monkeypatch.setattr(market.provider, "get_best_quote", best_quote)
    trades = [TradeRequest(uuid.uuid4(), RUB_ISIN, 1)]
    with pytest.raises(QuoteConfirmationRequired) as confirmation:
        await service.calculate(user_id, trades)
    assert await count(sessions, Calculation) == 0
    assert await count(sessions, CalculationTrade) == 0
    snapshot_id = uuid.UUID(confirmation.value.quotes[0]["snapshot_id"])
    accepted = await service.calculate(user_id, trades, confirmed_quote_ids={snapshot_id})
    assert accepted.trades[0].snapshot_id == snapshot_id
    assert len(calls) == 1
    async with UnitOfWork(sessions) as uow:
        saved = await uow.calculations.get_for_user(accepted.id, user_id)
        assert saved.market_date == DAY
        assert saved.warnings[0]["quote_date"] == older_day.isoformat()
    clock.value += timedelta(minutes=15)
    refreshed = await service.calculate(user_id, trades)
    assert refreshed.trades[0].snapshot_id != snapshot_id
    assert len(calls) == 2


async def test_calculation_reuses_bond_and_daily_fx_and_preserves_history(
    daily_db, cached_services
):
    sessions, _, user_id, _ = daily_db
    service, market, fx, moex, cbr_calls, _ = cached_services
    requests = [
        TradeRequest(uuid.uuid4(), RUB_ISIN, 3),
        TradeRequest(uuid.uuid4(), CNY_ISIN, 2),
        TradeRequest(uuid.uuid4(), RUB_ISIN, -1),
    ]
    # Предварительный поиск использует тот же персистентный кэш.
    await market.resolve_snapshots([RUB_ISIN], calculation_date=DAY)
    first = await service.calculate(user_id, requests)
    calls_after_first = len(moex.calls)
    assert len(cbr_calls) == 1
    assert await fx.get_currencies(DAY) == ["RUB", "CNY", "USD"]
    second = await service.calculate(user_id, requests)
    moex.fail = True
    third = await service.calculate(user_id, requests)
    assert len(moex.calls) == calls_after_first
    assert len(cbr_calls) == 1
    assert first.total_dv01_rub == second.total_dv01_rub == third.total_dv01_rub
    assert [t.snapshot_id for t in first.trades] == [t.snapshot_id for t in second.trades]
    assert first.trades[0].snapshot_id == first.trades[2].snapshot_id
    assert first.trades[1].fx_rate.rub_per_unit == 11
    assert await count(sessions, InstrumentSnapshot) == 2
    assert await count(sessions, FXRateBatch) == 1
    assert await count(sessions, FXRateSnapshot) == 3  # CNY, USD и локальный RUB
    async with UnitOfWork(sessions) as uow:
        history = await uow.calculations.get_for_user(first.id, user_id)
        assert history.market_date == DAY
        assert history.data_policy_version == "moex-provider-risk-v5"
        assert all(t.fx_snapshot_id and t.snapshot_id for t in history.trades)
        assert history.trades[1].snapshot.settlement_date == DAY
        assert history.trades[1].fx_snapshot.batch_id is not None
        assert await uow.calculations.get_for_user(first.id, uuid.uuid4()) is None


async def test_concurrent_callers_share_one_load(daily_db, cached_services):
    sessions, coordinator, _, engine = daily_db
    _, market, fx, moex, cbr_calls, clock = cached_services
    other = FetchCoordinator(engine)
    try:
        another_market = MoexMarketDataService(sessions, market.provider, other, clock=clock)
        another_fx = DailyFXService(sessions, fx.provider, other, clock=clock)
        results = await asyncio.gather(
            market.resolve_snapshots([CNY_ISIN], calculation_date=DAY),
            another_market.resolve_snapshots([CNY_ISIN], calculation_date=DAY),
            fx.get_snapshot("CNY", DAY),
            another_fx.get_snapshot("USD", DAY),
        )
        assert results[0][CNY_ISIN].id == results[1][CNY_ISIN].id
        assert len(cbr_calls) == 1
        assert (
            sum(r.url.path.endswith("/apps/bondization/yieldscalculator") for r in moex.calls) == 1
        )
        assert await count(sessions, InstrumentSnapshot) == 1
    finally:
        await other.dispose()


async def test_new_service_after_restart_uses_database_cache(daily_db, cached_services):
    sessions, coordinator, _, _ = daily_db
    _, market, fx, moex, cbr_calls, clock = cached_services
    first = await fx.get_snapshot("CNY", DAY)
    await market.resolve_snapshots([RUB_ISIN], calculation_date=DAY)
    before = len(moex.calls)
    replacement = DailyFXService(sessions, fx.provider, coordinator, clock=clock)
    replacement_market = MoexMarketDataService(sessions, market.provider, coordinator, clock=clock)
    assert (await replacement.get_snapshot("CNY", DAY)).id == first.id
    await replacement_market.resolve_snapshots([RUB_ISIN], calculation_date=DAY)
    assert len(cbr_calls) == 1 and len(moex.calls) == before


async def test_new_day_reloads_full_fx_but_accepts_older_effective_date(daily_db, cached_services):
    _, _, fx, _, calls, clock = cached_services
    first = await fx.get_snapshot("CNY", DAY)
    clock.value = NOW + timedelta(days=1)
    second = await fx.get_snapshot("CNY", DAY + timedelta(days=1))
    assert first.id != second.id and len(calls) == 2
    assert second.effective_date == DAY
    assert calls[-1].url.params["date_req"] == (DAY + timedelta(days=1)).strftime("%d/%m/%Y")


async def test_rub_does_not_fetch_daily_document(daily_db, cached_services):
    _, _, fx, _, calls, _ = cached_services
    assert (await fx.get_snapshot("RUB", DAY)).rub_per_unit == 1
    assert (await fx.get_snapshot("RUB", DAY)).rub_per_unit == 1
    assert calls == []


async def test_unknown_currency_does_not_reload_ready_batch(daily_db, cached_services):
    _, _, fx, _, calls, _ = cached_services
    await fx.get_snapshot("CNY", DAY)
    with pytest.raises(FXRateUnavailableError):
        await fx.get_snapshot("AED", DAY)
    assert len(calls) == 1


async def test_failed_second_instrument_leaves_no_partial_calculation(daily_db, cached_services):
    sessions, _, user_id, _ = daily_db
    service, _, _, _, _, _ = cached_services
    with pytest.raises(PortfolioMarketDataError) as failure:
        await service.calculate(
            user_id,
            [
                TradeRequest(uuid.uuid4(), RUB_ISIN, 1),
                TradeRequest(uuid.uuid4(), "XS0157815647", 1),
            ],
        )
    assert isinstance(failure.value.errors["XS0157815647"], InstrumentNotFoundError)
    assert await count(sessions, Calculation) == 0
    assert await count(sessions, CalculationTrade) == 0


async def test_error_after_flush_rolls_back_entire_calculation(daily_db, cached_services):
    sessions, _, user_id, _ = daily_db
    _, market, fx, _, _, clock = cached_services

    class FailingUow(UnitOfWork):
        async def __aenter__(self):
            await super().__aenter__()
            original = self.calculations.add

            async def fail(calculation, trades):
                await original(calculation, trades)
                raise RuntimeError("simulated failure after flush")

            self.calculations.add = fail
            return self

    service = CalculationService(FailingUow(sessions), market, fx_cache=fx, clock=clock)
    with pytest.raises(RuntimeError):
        await service.calculate(user_id, [TradeRequest(uuid.uuid4(), CNY_ISIN, 1)])
    assert await count(sessions, Calculation) == await count(sessions, CalculationTrade) == 0
    assert await count(sessions, FXRateBatch) == 1


async def test_bad_xml_never_publishes_partial_batch_and_lock_is_released(daily_db):
    sessions, coordinator, _, _ = daily_db
    bad = (
        b'<ValCurs Date="09.12.2026"><Valute><CharCode>CNY</CharCode>'
        b"<Nominal>1</Nominal><Value>11</Value></Valute><Valute><CharCode>USD</CharCode>"
        b"<Nominal>0</Nominal><Value>80</Value></Valute></ValCurs>"
    )
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, content=bad))
    ) as client:
        fx = DailyFXService(
            sessions,
            CBRRateAdapter(client=client, clock=lambda: NOW),
            coordinator,
            clock=lambda: NOW,
        )
        for _ in range(2):
            with pytest.raises(FXRateUnavailableError):
                await fx.get_snapshot("CNY", DAY)
    assert await count(sessions, FXRateBatch) == await count(sessions, FXRateSnapshot) == 0


async def test_moex_cache_rejects_other_source_and_yesterday(daily_db, cached_services):
    sessions, _, _, _ = daily_db
    _, market, _, moex, _, _ = cached_services
    first = (await market.resolve_snapshots([RUB_ISIN], calculation_date=DAY))[RUB_ISIN]
    first_calls = len(moex.calls)
    async with sessions.begin() as session:
        await session.execute(
            update(InstrumentSnapshot).where(InstrumentSnapshot.id == first.id).values(source="csv")
        )
    second = (await market.resolve_snapshots([RUB_ISIN], calculation_date=DAY))[RUB_ISIN]
    assert first.id != second.id and len(moex.calls) > first_calls
    second_calls = len(moex.calls)
    async with sessions.begin() as session:
        await session.execute(
            update(InstrumentSnapshot)
            .where(InstrumentSnapshot.id == second.id)
            .values(fetched_at=NOW - timedelta(days=1))
        )
    third = (await market.resolve_snapshots([RUB_ISIN], calculation_date=DAY))[RUB_ISIN]
    assert third.id != second.id and len(moex.calls) > second_calls


async def test_another_user_reuses_shared_market_and_fx_cache(daily_db, cached_services):
    sessions, _, first_user, _ = daily_db
    service, _, _, moex, cbr_calls, _ = cached_services
    request = [TradeRequest(uuid.uuid4(), CNY_ISIN, 1)]
    first = await service.calculate(first_user, request)
    async with sessions.begin() as session:
        second_user = User(email="another@example.com", password_hash="test-only")
        session.add(second_user)
    before = len(moex.calls)
    second = await service.calculate(second_user.id, request)
    assert first.trades[0].snapshot_id == second.trades[0].snapshot_id
    assert len(moex.calls) == before and len(cbr_calls) == 1
    async with UnitOfWork(sessions) as uow:
        assert await uow.calculations.get_for_user(first.id, second_user.id) is None
