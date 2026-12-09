import copy
import ssl
from datetime import datetime, time, timedelta
from decimal import Decimal

import httpx
import pytest

from app.domain.enums import CouponType, MarketDataSource
from app.domain.errors import (
    IncompleteMarketDataError,
    InstrumentNotFoundError,
    ProviderUnavailableError,
    StaleMarketDataError,
    UnsupportedInstrumentError,
)
from app.providers.moex import MoexBondDataProvider, normalize_moex_bond
from app.providers.moex_http import MoexClient, moex_ssl_context, records
from app.services.market_data import MOSCOW
from tests.moex_fixture import CNY_ISIN, DAY, NOW, RUB_ISIN, RecordedMoex


@pytest.mark.parametrize("isin,currency", [(RUB_ISIN, "RUB"), (CNY_ISIN, "CNY")])
async def test_direct_provider_resolves_isin_outside_old_csv(isin, currency):
    fixture = RecordedMoex()
    async with httpx.AsyncClient(transport=httpx.MockTransport(fixture)) as client:
        bond = await MoexBondDataProvider(MoexClient(client), clock=lambda: NOW).get_bond(isin)
    assert bond.isin == isin and bond.currency == currency
    assert bond.source is MarketDataSource.MOEX and bond.coupon_type is CouponType.FIXED
    assert bond.modified_duration > 0 and bond.convexity > 0
    assert bond.quote_as_of_date == bond.risk_as_of_date == DAY
    assert bond.quote_value > bond.accrued_per_bond
    assert bond.accrued_as_of_date == bond.settlement_date
    bond.validate_freshness(calculation_date=DAY, last_trading_date=DAY)
    assert all("/markets/bonds/securities.json" not in r.url.path for r in fixture.calls)
    if isin == RUB_ISIN:
        assert bond.provider_instrument_id != bond.isin  # OFZ: SU… и RU…


async def test_missing_isin_is_not_replaced_by_first_search_result():
    async with httpx.AsyncClient(transport=httpx.MockTransport(RecordedMoex())) as client:
        with pytest.raises(InstrumentNotFoundError):
            await MoexBondDataProvider(MoexClient(client)).get_bond("XS0157815647")


async def test_provider_error_retries_are_bounded():
    fixture = RecordedMoex()
    fixture.fail = True
    async with httpx.AsyncClient(transport=httpx.MockTransport(fixture)) as client:
        with pytest.raises(ProviderUnavailableError):
            await MoexBondDataProvider(MoexClient(client)).get_bond(RUB_ISIN)
    assert len(fixture.calls) == 3


def fixed_fields():
    docs = RecordedMoex().responses
    card = next(
        d
        for url, d in docs.items()
        if "/securities/SU26238RMFS4.json" in url and "description" in d
    )
    doc = next(d for url, d in docs.items() if "/markets/bonds/securities/SU26238RMFS4.json" in url)
    description = {r["name"]: r["value"] for r in records(card, "description")}
    security = next(r for r in records(doc, "securities") if r["BOARDID"] == "TQOB")
    quote = next(r for r in records(doc, "marketdata") if r["BOARDID"] == "TQOB")
    calculated = next(
        d["calculated"] for url, d in docs.items() if "yieldscalculator" in url and "SU26238" in url
    )
    return copy.deepcopy((security, quote, description, {"isin": RUB_ISIN}, calculated))


@pytest.mark.parametrize(
    "change",
    ["risk_missing", "price_mismatch", "wrong_currency", "offer", "no_trades", "old_quote"],
)
def test_incomplete_or_inconsistent_fixed_data_is_rejected(change):
    security, quote, description, issuer, calc = fixed_fields()
    if change == "risk_missing":
        calc["MODIFIEDDURATION"] = None
    if change == "price_mismatch":
        calc["PRICEPRC"] = "1"
    if change == "wrong_currency":
        calc["FACEUNIT"] = "USD"
    if change == "offer":
        calc["OFFERDATE"] = "2027-01-01"
    if change == "no_trades":
        quote["NUMTRADES"] = 0
    if change == "old_quote":
        quote["SYSTIME"] = "2020-01-01 12:00:00"
    with pytest.raises(
        (IncompleteMarketDataError, UnsupportedInstrumentError, StaleMarketDataError)
    ):
        normalize_moex_bond(
            security, quote, description, issuer, trade_date=DAY, fetched_at=NOW, calculated=calc
        )


def test_floating_retains_actual_t_plus_one_accrual_date():
    security, quote, description, issuer, _ = fixed_fields()
    security["BONDTYPE"] = "Облигация с плавающим купоном"
    bond = normalize_moex_bond(security, quote, description, issuer, trade_date=DAY, fetched_at=NOW)
    assert bond.settlement_date == DAY + timedelta(days=1)
    assert bond.accrued_as_of_date == bond.settlement_date
    bond.validate_freshness(calculation_date=DAY, last_trading_date=DAY)
    from app.services.calculation import calculate_trade_metrics

    metrics = calculate_trade_metrics(bond, 2, Decimal(1))
    assert metrics.current_fair_value_rub == bond.quote_value * 2
    assert metrics.duration_used == Decimal(1) / bond.coupon_frequency
    assert metrics.convexity_used == 0


def test_moex_context_keeps_tls_verification_enabled():
    context = moex_ssl_context()
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True


async def test_server_market_date_comes_from_moex_metadata():
    async with httpx.AsyncClient(transport=httpx.MockTransport(RecordedMoex())) as client:
        day, valid_until = await MoexBondDataProvider(
            MoexClient(client), clock=lambda: NOW
        ).get_market_context()
    assert day == DAY
    assert valid_until.date() == DAY + timedelta(days=1)


@pytest.mark.parametrize("closed,before_open", [(True, False), (False, True), (False, False)])
async def test_market_date_uses_official_schedule_not_weekday_guess(closed, before_open):
    now = datetime.combine(DAY, time(5 if before_open else 12), MOSCOW)

    def respond(request):
        if request.url.path.endswith("stock.json"):
            return httpx.Response(
                200,
                json={
                    "dailytable": {
                        "columns": ["date", "is_work_day", "start_time"],
                        "data": [[DAY.isoformat(), 0 if closed else 1, "06:20:00"]],
                    },
                    "timetable": {"columns": [], "data": []},
                },
            )
        return httpx.Response(
            200,
            json={
                "dataversion": {
                    "columns": ["trade_date"],
                    "data": [[(DAY - timedelta(days=1)).isoformat()]],
                }
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        provider = MoexBondDataProvider(MoexClient(client), clock=lambda: now)
        if not closed and not before_open:
            with pytest.raises(StaleMarketDataError):
                await provider.get_market_context()
        else:
            day, until = await provider.get_market_context()
            assert day == DAY - timedelta(days=1)
            assert (
                until == datetime.combine(DAY + timedelta(days=1), time(), MOSCOW)
                if closed
                else until == datetime.combine(DAY, time(6, 20), MOSCOW)
            )


@pytest.mark.parametrize(
    "document",
    [
        {"dataversion": {"columns": ["trade_date"], "data": []}},
        {"dataversion": {"columns": ["trade_date"], "data": [["bad"]]}},
    ],
)
async def test_broken_market_metadata_is_a_domain_error(document):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=document))
    ) as client:
        with pytest.raises(IncompleteMarketDataError):
            await MoexBondDataProvider(MoexClient(client), clock=lambda: NOW).get_market_context()
