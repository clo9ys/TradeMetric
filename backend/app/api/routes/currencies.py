from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import CurrentSession, get_daily_fx_service
from app.domain.errors import FXRateUnavailableError
from app.services.fx_cache import DailyFXService
from app.services.market_data import MOSCOW

router = APIRouter(prefix="/api", tags=["currencies"])


@router.get("/currencies")
async def currencies(
    _: CurrentSession,
    adapter: Annotated[DailyFXService, Depends(get_daily_fx_service)],
) -> dict[str, list[str]]:
    try:
        codes = await adapter.get_currencies(datetime.now(MOSCOW).date())
    except FXRateUnavailableError as error:
        raise HTTPException(
            503, "Не удалось загрузить список валют. Попробуйте ещё раз."
        ) from error
    return {"currencies": codes}


@router.get("/currencies/rates")
async def currency_rates(
    _: CurrentSession,
    adapter: Annotated[DailyFXService, Depends(get_daily_fx_service)],
    requested_date: date | None = None,
) -> dict[str, object]:
    requested_date = requested_date or datetime.now(MOSCOW).date()
    try:
        rows = await adapter.get_display_snapshots(requested_date)
    except FXRateUnavailableError as error:
        raise HTTPException(503, str(error)) from error
    first = next(iter(rows.values()))
    return {
        "requested_date": requested_date.isoformat(),
        "effective_date": first.effective_date.isoformat(),
        "fetched_at": first.fetched_at.isoformat(),
        "source": "CBR",
        "rates": {"RUB": "1", **{code: str(row.rub_per_unit) for code, row in rows.items()}},
    }
