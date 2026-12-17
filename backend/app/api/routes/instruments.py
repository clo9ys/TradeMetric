from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import CurrentSession, get_market_data_service
from app.config import get_settings
from app.domain.errors import InstrumentNotFoundError, MarketDataError
from app.domain.isin import validate_isin
from app.providers.csv import CsvBondDataProvider
from app.providers.factory import build_bond_provider
from app.services.market_data import MOSCOW
from app.services.moex_cache import MoexMarketDataService

router = APIRouter(prefix="/api/instruments", tags=["instruments"])


@router.get("")
async def instruments(_: CurrentSession) -> dict[str, object]:
    settings = get_settings()
    if settings.bond_data_source == "moex":
        return {"source": "moex", "catalog_available": False, "instruments": []}
    provider, source = build_bond_provider(settings)
    bonds = await provider.list_bonds() if isinstance(provider, CsvBondDataProvider) else ()
    return {
        "source": source.value,
        "catalog_available": isinstance(provider, CsvBondDataProvider),
        "instruments": [
            {
                "isin": bond.isin,
                "issue_name": bond.issue_name,
                "issuer_name": bond.issuer_name,
                "currency": bond.currency,
                "coupon_type": bond.coupon_type.value,
                "quote_as_of_date": bond.quote_as_of_date.isoformat(),
                "default_quantity": 1,
            }
            for bond in bonds
        ],
    }


@router.get("/{isin}")
async def instrument(
    isin: str,
    _: CurrentSession,
    market: Annotated[object, Depends(get_market_data_service)],
) -> dict[str, object]:
    isin = validate_isin(isin)
    try:
        snapshots = await market.resolve_snapshots(
            [isin],
            calculation_date=datetime.now(UTC).astimezone(MOSCOW).date(),
        )
    except InstrumentNotFoundError:
        raise
    except MarketDataError as error:
        if not isinstance(market, MoexMarketDataService):
            raise
        card = await market.provider.get_instrument(isin)
        return {**card, "calculation_issue": str(error)}
    row = snapshots[isin]
    return {
        "isin": row.isin,
        "source": row.source,
        "snapshot_id": str(row.id),
        "settlement_date": row.settlement_date.isoformat() if row.settlement_date else None,
        "issue_name": row.issue_name,
        "issuer_name": row.issuer_name,
        "currency": row.currency,
        "settlement_currency": row.settlement_currency,
        "coupon_type": row.coupon_type,
        "quote_as_of_date": row.quote_as_of_date.isoformat(),
        "quote_lag_sessions": row.quote_lag_sessions,
        "offer_date_used": row.offer_date_used.isoformat() if row.offer_date_used else None,
        "calculation_issue": None,
        "default_quantity": 1,
    }
