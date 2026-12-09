import uuid
from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, DateTime, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class FXRateBatch(Base):
    """Публикуется только целиком: один проверенный XML на московский день."""

    __tablename__ = "fx_rate_batches"
    __table_args__ = (
        UniqueConstraint("source", "requested_date"),
        CheckConstraint("effective_date <= requested_date", name="effective_not_future"),
        CheckConstraint("rate_count > 0", name="rate_count_positive"),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid()
    )
    source: Mapped[str] = mapped_column(String(50))
    requested_date: Mapped[date] = mapped_column(Date)
    effective_date: Mapped[date] = mapped_column(Date)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    rate_count: Mapped[int]


class MarketDayContext(Base):
    """Серверная дата рынка, подтверждённая метаданными MOEX."""

    __tablename__ = "market_day_contexts"
    __table_args__ = (
        UniqueConstraint("source", "requested_date"),
        CheckConstraint("market_date <= requested_date", name="market_not_future"),
    )
    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid()
    )
    source: Mapped[str] = mapped_column(String(20))
    requested_date: Mapped[date] = mapped_column(Date)
    market_date: Mapped[date] = mapped_column(Date)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    valid_until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
