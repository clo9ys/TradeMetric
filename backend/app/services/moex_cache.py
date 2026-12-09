import logging
from datetime import UTC, date, datetime

from sqlalchemy import select

from app.db.models import MarketDayContext
from app.db.repositories.snapshot import SnapshotRepository
from app.domain.errors import IncompleteMarketDataError, StaleMarketDataError
from app.domain.isin import validate_isin
from app.providers.moex import MoexBondDataProvider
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
        for isin in dict.fromkeys(validate_isin(i) for i in isins):
            async with self.coordinator.hold(f"moex-bond:{calculation_date}:{isin}"):
                async with self.sessions() as session:
                    cached = await SnapshotRepository(session).get_fetched_on_date(
                        [isin], calculation_date, source="moex"
                    )
                    for snapshot in cached:
                        if snapshot.source != "moex":
                            continue
                        try:
                            snapshot_to_data(snapshot).validate_freshness(
                                calculation_date=calculation_date, last_trading_date=market_date
                            )
                        except (IncompleteMarketDataError, StaleMarketDataError):
                            continue
                        resolved[isin] = snapshot
                        logger.info("cache_hit source=moex isin=%s date=%s", isin, calculation_date)
                        break
                if isin in resolved:
                    continue
                logger.info("cache_miss source=moex isin=%s date=%s", isin, calculation_date)
                data = await self.provider.get_bond(isin)
                if data.isin != isin or data.source.value != "moex":
                    raise IncompleteMarketDataError("MOEX вернула другой инструмент или источник")
                data.validate_freshness(
                    calculation_date=calculation_date, last_trading_date=market_date
                )
                if data.fetched_at.astimezone(MOSCOW).date() != calculation_date:
                    raise StaleMarketDataError("Данные загружены не в день расчёта по Москве")
                snapshot = _to_snapshot(data)
                async with self.sessions.begin() as session:
                    session.add(snapshot)
                resolved[isin] = snapshot
        # Кэш уже сохранён отдельно. Ошибка расчёта не удаляет пригодный кэш.
        return PreparedMarketData(resolved, ())

    async def resolve_snapshots(self, isins, *, calculation_date, last_trading_date=None):
        return (
            await self.prepare_snapshots(
                isins, calculation_date=calculation_date, last_trading_date=last_trading_date
            )
        ).snapshots
