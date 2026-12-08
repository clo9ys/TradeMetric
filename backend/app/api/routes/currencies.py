from datetime import datetime

from fastapi import APIRouter, HTTPException

from app.config import get_settings
from app.domain.errors import FXRateUnavailableError
from app.providers.cbr import CBRRateAdapter
from app.services.market_data import MOSCOW

router = APIRouter(prefix="/api", tags=["currencies"])


@router.get("/currencies")
async def currencies() -> dict[str, list[str]]:
    adapter = CBRRateAdapter.from_settings(get_settings())
    try:
        codes = await adapter.get_currencies(datetime.now(MOSCOW).date())
    except FXRateUnavailableError as error:
        raise HTTPException(
            503, "Не удалось загрузить список валют. Попробуйте ещё раз."
        ) from error
    return {"currencies": codes}
