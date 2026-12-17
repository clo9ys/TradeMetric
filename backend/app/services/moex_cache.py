import logging
from datetime import UTC, date, datetime

from sqlalchemy import select

from app.db.models import MarketDayContext
from app.db.repositories.snapshot import SnapshotRepository
from app.domain.errors import (
    IncompleteMarketDataError,
    MarketDataError,
    PortfolioMarketDataError,
    StaleMarketDataError,
)
from app.domain.isin import validate_isin
from app.providers.moex import MAX_QUOTE_LAG, QUOTE_RECHECK, MoexBondDataProvider
from app.services.market_data import MOSCOW, PreparedMarketData, _to_snapshot, snapshot_to_data

logger = logging.getLogger(__name__)


class MoexMarketDataService:
    """Персистентный дневной кэш, общий для поиска инструмента и расчёта."""

    def __init__(self, session_factory, provider: MoexBondDataProvider, coordinator, *, clock=None):
        self.sessions = session_factory
        self.provider = provider
        self.coordinator = coordinator
        self.clock = clock or (lambda: datetime.now(UTC))

    async def market_date(self, calculation_date: date) -> date:
        async with self.coordinator.hold(f"moex-market-date:{calculation_date}"):
            async with self.sessions() as session:
                row = await session.scalar(
                    select(MarketDayContext).where(
                        MarketDayContext.source == "moex",
                        MarketDayContext.requested_date == calculation_date,
                    )
                )
                now = self.clock()
                if row and row.valid_until > now:
                    return row.market_date
            market_date, valid_until = await self.provider.get_market_context()
            if market_date > calculation_date:
                raise StaleMarketDataError("MOEX вернула будущую дату торгов")
            async with self.sessions.begin() as session:
                row = await session.scalar(
                    select(MarketDayContext).where(
                        MarketDayContext.source == "moex",
                        MarketDayContext.requested_date == calculation_date,
                    )
                )
                if row is None:
                    row = MarketDayContext(source="moex", requested_date=calculation_date)
                    session.add(row)
                row.market_date = market_date
                row.checked_at = now
                row.valid_until = valid_until
            return market_date

    async def prepare_snapshots(self, isins, *, calculation_date, last_trading_date=None):
        # Клиентская дата намеренно не определяет свежесть MOEX.
        market_date = await self.market_date(calculation_date)
        resolved = {}
        errors: dict[str, MarketDataError] = {}
        unique_isins = list(dict.fromkeys(validate_isin(i) for i in isins))
        for isin in unique_isins:
            try:
                resolved[isin] = await self._resolve_one(isin, calculation_date, market_date)
            except MarketDataError as error:
                if len(unique_isins) == 1:
                    raise
                errors[isin] = error
        if errors:
            raise PortfolioMarketDataError(errors)
        # Пригодные снимки записаны отдельно от расчёта портфеля.
        return PreparedMarketData(resolved, ())

    async def _resolve_one(self, isin: str, calculation_date: date, market_date: date):
        async with self.coordinator.hold(f"moex-bond:{calculation_date}:{isin}"):
            async with self.sessions() as session:
                cached = await SnapshotRepository(session).get_fetched_on_date(
                    [isin], calculation_date, source="moex"
                )
                for snapshot in cached:
                    if (
                        snapshot.market_reference_date != market_date
                        or snapshot.offer_date_used is not None
                        or "риск по графику выплат MOEX до погашения" in snapshot.quote_source
                        or "риск к погашению после закрытия оферт" in snapshot.quote_source
                        or snapshot.quote_lag_sessions is None
                        or not 0 <= snapshot.quote_lag_sessions <= MAX_QUOTE_LAG
                        or snapshot.quote_as_of_date > market_date
                        or (
                            snapshot.quote_fallback_reason is not None
                            and self.clock() - snapshot.fetched_at >= QUOTE_RECHECK
                        )
                    ):
                        continue
                    try:
                        snapshot_to_data(snapshot).validate_freshness(
                            calculation_date=calculation_date,
                            last_trading_date=snapshot.quote_as_of_date,
                        )
                    except (IncompleteMarketDataError, StaleMarketDataError):
                        continue
                    logger.info("cache_hit source=moex isin=%s date=%s", isin, calculation_date)
                    return snapshot
            logger.info("cache_miss source=moex isin=%s date=%s", isin, calculation_date)
            quote = await self.provider.get_best_quote(isin, market_date)
            data = quote.bond
            if data.isin != isin or data.source.value != "moex":
                raise IncompleteMarketDataError("MOEX вернула другой инструмент или источник")
            if data.quote_as_of_date > market_date or not 0 <= quote.lag <= MAX_QUOTE_LAG:
                raise StaleMarketDataError(f"{isin}: котировка вне разрешённых торговых дат")
            data.validate_freshness(
                calculation_date=calculation_date, last_trading_date=data.quote_as_of_date
            )
            if data.fetched_at.astimezone(MOSCOW).date() != calculation_date:
                raise StaleMarketDataError("Данные загружены не в день расчёта по Москве")
            snapshot = _to_snapshot(data)
            snapshot.market_reference_date = market_date
            snapshot.quote_lag_sessions = quote.lag
            snapshot.quote_fallback_reason = quote.fallback_reason
            async with self.sessions.begin() as session:
                session.add(snapshot)
            return snapshot

    async def resolve_snapshots(self, isins, *, calculation_date, last_trading_date=None):
        return (
            await self.prepare_snapshots(
                isins, calculation_date=calculation_date, last_trading_date=last_trading_date
            )
        ).snapshots
