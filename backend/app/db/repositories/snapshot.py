from collections.abc import Sequence
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import InstrumentSnapshot


class SnapshotRepository:
    """Неизменяемые снимки могут повторно использоваться расчётами одного дня"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_fetched_on_date(
        self, isins: Sequence[str], calculation_date: date, *, source: str | None = None
    ) -> list[InstrumentSnapshot]:
        """Ищет снимки, загруженные в дату расчёта по Москве, начиная с новых"""
        if not isins:
            return []
        moscow = timezone(timedelta(hours=3))
        start = datetime.combine(calculation_date, time(), moscow)
        statement = (
            select(InstrumentSnapshot)
            .where(
                InstrumentSnapshot.isin.in_(isins),
                InstrumentSnapshot.fetched_at >= start,
                InstrumentSnapshot.fetched_at < start + timedelta(days=1),
            )
            .order_by(InstrumentSnapshot.fetched_at.desc())
        )
        if source is not None:
            statement = statement.where(InstrumentSnapshot.source == source)
        result = await self._session.scalars(statement)
        return list(result)

    async def add_many(self, snapshots: Sequence[InstrumentSnapshot]) -> None:
        """Добавляет снимки и получает их идентификаторы через flush"""
        self._session.add_all(snapshots)
        await self._session.flush()
