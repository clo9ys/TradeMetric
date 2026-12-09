import asyncio
import hashlib
import time
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from app.domain.errors import ProviderUnavailableError


class FetchCoordinator:
    """Межпроцессный single flight. Во время HTTP SQL-транзакция закрыта.

    Session advisory lock принадлежит выделенному соединению. Отдельный NullPool
    не занимает соединения основного пула, пока ожидаются другие загрузчики.
    PostgreSQL сам освобождает блокировку при разрыве соединения/падении процесса.
    """

    def __init__(self, engine: AsyncEngine):
        self.engine = create_async_engine(engine.url, poolclass=NullPool)

    @asynccontextmanager
    async def hold(self, key: str):
        lock_id = int.from_bytes(hashlib.sha256(key.encode()).digest()[:8], signed=True)
        deadline = time.monotonic() + 45
        while True:
            connection = await self.engine.connect()
            try:
                acquired = await connection.scalar(
                    text("SELECT pg_try_advisory_lock(:key)"), {"key": lock_id}
                )
                await connection.commit()
            except BaseException:
                await connection.close()
                raise
            if acquired:
                break
            await connection.close()
            if time.monotonic() >= deadline:
                raise ProviderUnavailableError("Загрузка данных уже выполняется. Повторите запрос.")
            await asyncio.sleep(0.05)
        try:
            yield
        finally:
            # NullPool закрывает реальное соединение, освобождая session lock даже
            # при отмене запроса. Не возвращаем запертое соединение в общий пул.
            await asyncio.shield(connection.close())

    async def dispose(self):
        await self.engine.dispose()
