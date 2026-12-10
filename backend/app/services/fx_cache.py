import logging
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select

from app.db.models import FXRateBatch, FXRateSnapshot
from app.domain.errors import FXRateUnavailableError
from app.providers.fx import FXRate
from app.services.market_data import MOSCOW

logger = logging.getLogger(__name__)


def snapshot_rate(snapshot: FXRateSnapshot) -> FXRate:
    return FXRate(
        snapshot.rub_per_unit,
        snapshot.effective_date,
        snapshot.source,
        snapshot.currency,
        snapshot.fetched_at,
    )


class DailyFXService:
    def __init__(self, session_factory, provider, coordinator, *, clock=None):
        self.sessions = session_factory
        self.provider = provider
        self.coordinator = coordinator
        self.clock = clock or (lambda: datetime.now(UTC))

    async def _read_batch(self, calculation_date):
        async with self.sessions() as session:
            batch = await session.scalar(
                select(FXRateBatch).where(
                    FXRateBatch.source == "CBR",
                    FXRateBatch.requested_date == calculation_date,
                )
            )
            if batch is None:
                return None
            rows = list(
                await session.scalars(
                    select(FXRateSnapshot).where(
                        FXRateSnapshot.batch_id == batch.id,
                    )
                )
            )
            if (
                len(rows) != batch.rate_count
                or not rows
                or batch.fetched_at.astimezone(MOSCOW).date() != calculation_date
                or batch.completed_at < batch.fetched_at
            ):
                raise FXRateUnavailableError("Дневной набор ЦБ повреждён или неполон")
            for row in rows:
                snapshot_rate(row).validate_for(row.currency, calculation_date)
                if (
                    row.source != "CBR"
                    or row.requested_date != calculation_date
                    or row.effective_date != batch.effective_date
                    or row.fetched_at != batch.fetched_at
                ):
                    raise FXRateUnavailableError("Несогласованные данные дневного набора ЦБ")
            return {row.currency: row for row in rows}

    async def get_daily_snapshots(self, calculation_date):
        async with self.coordinator.hold(f"cbr-day:{calculation_date}"):
            rows = await self._read_batch(calculation_date)
            if rows is not None:
                logger.info("cache_hit source=CBR date=%s", calculation_date)
                return rows
            logger.info("cache_miss source=CBR date=%s", calculation_date)
            rates = await self.provider.get_daily_rates(calculation_date)
            if not rates:
                raise FXRateUnavailableError("ЦБ вернул пустой набор курсов")
            for code, rate in rates.items():
                rate.validate_for(code, calculation_date)
                if rate.fetched_at.astimezone(MOSCOW).date() != calculation_date:
                    raise FXRateUnavailableError("Курсы получены не в день расчёта по Москве")
            effective_dates = {r.effective_date for r in rates.values()}
            fetched_times = {r.fetched_at for r in rates.values()}
            if len(effective_dates) != 1 or len(fetched_times) != 1:
                raise FXRateUnavailableError("Несогласованный дневной документ ЦБ")
            batch = FXRateBatch(
                source="CBR",
                requested_date=calculation_date,
                effective_date=next(iter(effective_dates)),
                fetched_at=next(iter(fetched_times)),
                completed_at=self.clock(),
                rate_count=len(rates),
            )
            async with self.sessions.begin() as session:
                session.add(batch)
                await session.flush()
                snapshots = {
                    code: FXRateSnapshot(
                        batch_id=batch.id,
                        currency=code,
                        rub_per_unit=rate.rub_per_unit,
                        source=rate.source,
                        requested_date=calculation_date,
                        effective_date=rate.effective_date,
                        fetched_at=rate.fetched_at,
                    )
                    for code, rate in rates.items()
                }
                session.add_all(list(snapshots.values()))
            return snapshots

    async def get_display_snapshots(self, requested_date):
        """Для истории используем только набор, сохранённый на дату расчёта."""
        today = self.clock().astimezone(MOSCOW).date()
        if requested_date > today:
            raise FXRateUnavailableError("Нельзя получить курс на будущую дату")
        if requested_date == today:
            return await self.get_daily_snapshots(requested_date)
        rows = await self._read_batch(requested_date)
        if rows is None:
            raise FXRateUnavailableError("На дату этого расчёта нет сохранённого набора курсов ЦБ")
        return rows

    async def get_snapshot(self, currency, calculation_date):
        if currency != "RUB":
            rows = await self.get_daily_snapshots(calculation_date)
            if currency not in rows:
                raise FXRateUnavailableError(f"ЦБ не публикует курс {currency} на эту дату")
            return rows[currency]
        async with self.coordinator.hold(f"rub-day:{calculation_date}"):
            async with self.sessions() as session:
                row = await session.scalar(
                    select(FXRateSnapshot)
                    .where(
                        FXRateSnapshot.currency == "RUB",
                        FXRateSnapshot.source == "RUB",
                        FXRateSnapshot.requested_date == calculation_date,
                    )
                    .order_by(FXRateSnapshot.fetched_at.desc())
                )
                if row and row.fetched_at.astimezone(MOSCOW).date() == calculation_date:
                    snapshot_rate(row).validate_for("RUB", calculation_date)
                    return row
            row = FXRateSnapshot(
                currency="RUB",
                rub_per_unit=Decimal(1),
                source="RUB",
                requested_date=calculation_date,
                effective_date=calculation_date,
                fetched_at=self.clock(),
            )
            async with self.sessions.begin() as session:
                session.add(row)
            return row

    async def get_rate(self, currency, calculation_date):
        return snapshot_rate(await self.get_snapshot(currency, calculation_date))

    async def get_currencies(self, calculation_date):
        rows = await self.get_daily_snapshots(calculation_date)
        return ["RUB"] + sorted(rows)
