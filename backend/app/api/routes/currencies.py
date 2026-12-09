from datetime import datetime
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
