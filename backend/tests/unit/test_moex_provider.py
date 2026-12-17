import copy
import ssl
from datetime import datetime, time, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock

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
from app.providers.moex import FIXED_COUPON, HISTORY, MoexBondDataProvider, normalize_moex_bond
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


async def test_dollar_bond_on_ruble_board_requires_same_day_dollar_accrual(monkeypatch):
    isin = "XS0088543193"
    security = {
        "ISIN": isin,
        "SECID": isin,
        "BOARDID": "TQCB",
        "FACEUNIT": "USD",
        "CURRENCYID": "SUR",
        "FACEVALUE": 1000,
        "MATDATE": "2028-06-24",
        "COUPON_DETAILS": FIXED_COUPON,
        "BONDSUBTYPE": "До погашения",
    }
    quote = {
        "SECID": isin,
        "BOARDID": "TQCB",
        "TRADEDATE": DAY.isoformat(),
        "CLOSE": "105.3996",
        "NUMTRADES": 3,
    }
    reference = {
        **security,
        "BOARDID": "TQOD",
        "CURRENCYID": "USD",
        "TRADINGSESSION": 3,
        "TRADEDATE": DAY.isoformat(),
        "ACCINT": "60.5625",
    }
    async with httpx.AsyncClient(transport=httpx.MockTransport(RecordedMoex())) as client:
        provider = MoexBondDataProvider(MoexClient(client), clock=lambda: NOW)
        schedule = {
            "amortizations": [
                {
                    "secid": isin,
                    "isin": isin,
                    "faceunit": "USD",
                    "amortdate": "2028-06-24",
                    "value": 1000,
                }
            ],
            "coupons": [
                {
                    "secid": isin,
                    "isin": isin,
                    "faceunit": "USD",
                    "startdate": "2026-06-24",
                    "recorddate": "2028-06-23",
                    "coupondate": "2028-06-24",
                    "value": "63.75",
                }
            ],
            "offers": [],
        }
        monkeypatch.setattr(provider, "_payment_schedule", AsyncMock(return_value=schedule))

        async def normalize(accrual):
            return await provider._with_price(
                security,
                quote,
                {"COUPONFREQUENCY": 2},
                {"isin": isin},
                DAY,
                historical=True,
                usd_reference=accrual,
            )

        bond = await normalize(reference)
        assert (bond.currency, bond.settlement_currency) == ("USD", "RUB")
        assert bond.accrued_per_bond == Decimal("60.5625")
        assert bond.accrued_as_of_date == DAY
        assert bond.settlement_date is None
        assert bond.modified_duration > 0
        with pytest.raises(IncompleteMarketDataError, match="другой дате"):
            await normalize({**reference, "TRADEDATE": (DAY - timedelta(days=1)).isoformat()})


@pytest.mark.parametrize("coupon_details", [FIXED_COUPON, "Фиксированный с неизвестными купонами"])
async def test_fixed_risk_comes_from_calculator_without_loading_coupon_calendar(coupon_details):
    security, quote, description, issuer, calculated = fixed_fields()
    security.update(
        MATDATE="0000-00-00",
        PUTOPTIONDATE="2028-01-12",
        BONDSUBTYPE="До оферты (put)",
        COUPON_DETAILS=coupon_details,
    )
    fixture = RecordedMoex()
    async with httpx.AsyncClient(transport=httpx.MockTransport(fixture)) as client:
        moex = MoexClient(client)
        moex.get = AsyncMock(return_value={"calculated": calculated})
        provider = MoexBondDataProvider(moex, clock=lambda: NOW)
        bond = await provider._with_price(security, quote, description, issuer, DAY)
        moex.get.assert_awaited_once_with(
            "/apps/bondization/yieldscalculator",
            secid=security["SECID"],
            tradedate=DAY.isoformat(),
            calc_method="BY_PRICE_TO_MATURITY",
            calc_value=quote["LAST"],
        )
    assert bond.modified_duration == Decimal(calculated["MODIFIEDDURATION"])
    assert bond.convexity == Decimal(calculated["CONVEXITY"])
    assert bond.risk_as_of_date == DAY


def set_zero_maturity(fixture, *, floating):
    for doc in fixture.responses.values():
        if "securities" in doc and "marketdata" in doc:
            columns = doc["securities"]["columns"]
            for row in doc["securities"]["data"]:
                row[columns.index("MATDATE")] = "0000-00-00"
                if floating:
                    row[columns.index("BONDTYPE")] = "Облигация с плавающим купоном"
        if "description" in doc:
            for row in doc["description"]["data"]:
                if row[0] == "MATDATE":
                    row[2] = "0000-00-00"


@pytest.mark.parametrize("floating", [True, False])
async def test_zero_maturity_date_does_not_block_supported_bonds(floating):
    fixture = RecordedMoex()
    set_zero_maturity(fixture, floating=floating)
    async with httpx.AsyncClient(transport=httpx.MockTransport(fixture)) as client:
        provider = MoexBondDataProvider(MoexClient(client), clock=lambda: NOW)
        quote = await provider.get_best_quote(RUB_ISIN, DAY)
    assert quote.bond.coupon_type is (CouponType.FLOATING if floating else CouponType.FIXED)
    assert quote.bond.quote_as_of_date == DAY
    quote.bond.validate_freshness(calculation_date=DAY, last_trading_date=DAY)
    assert any("yieldscalculator" in call.url.path for call in fixture.calls) is not floating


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
    ["risk_missing", "price_mismatch", "wrong_currency", "wrong_horizon", "no_trades", "old_quote"],
)
def test_incomplete_or_inconsistent_fixed_data_is_rejected(change):
    security, quote, description, issuer, calc = fixed_fields()
    if change == "risk_missing":
        calc["MODIFIEDDURATION"] = None
    if change == "price_mismatch":
        calc["PRICEPRC"] = "1"
    if change == "wrong_currency":
        calc["FACEUNIT"] = "USD"
    if change == "wrong_horizon":
        calc["SELLTYPE"] = "OFFER"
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


@pytest.mark.parametrize("floating_without_maturity", [False, True])
async def test_archive_uses_market_sessions_and_passes_that_price_and_date_to_calculator(
    monkeypatch,
    floating_without_maturity,
):
    fixture = RecordedMoex()
    security, quote, _, _, calculator = fixed_fields()
    # У биржи опубликованы даты DAY−2, DAY−4, DAY−5. По бумаге есть сделки лишь на DAY−4.
    previous = [DAY - timedelta(days=offset) for offset in (2, 4, 5)]
    older = previous[1]
    for doc in fixture.responses.values():
        if "securities" in doc and "marketdata" in doc:
            index = doc["marketdata"]["columns"].index("LAST")
            for row in doc["marketdata"]["data"]:
                row[index] = None
    history = {
        **security,
        "TRADEDATE": older.isoformat(),
        "LASTTRADEDATE": older.isoformat(),
        "TRADINGSESSION": 3,
        "CLOSE": quote["LAST"],
        "NUMTRADES": 4,
    }
    if floating_without_maturity:
        set_zero_maturity(fixture, floating=True)
        history.update(
            MATDATE="0000-00-00",
            BONDTYPE="Облигация с плавающим купоном",
            ACCINT="10.25",
        )
    async with httpx.AsyncClient(transport=httpx.MockTransport(fixture)) as client:
        moex = MoexClient(client)
        recorded_get = moex.get

        async def get(path, **params):
            if path == HISTORY + "/securities.json":
                published = params["date"] in {day.isoformat() for day in previous}
                return {
                    "history": {
                        "columns": ["TRADEDATE"],
                        "data": [[params["date"]]] if published else [],
                    }
                }
            if path.startswith(HISTORY):
                return {"history": {"columns": list(history), "data": [list(history.values())]}}
            if "yieldscalculator" in path:
                assert not floating_without_maturity
                assert params["tradedate"] == older.isoformat()
                assert Decimal(str(params["calc_value"])) == Decimal(str(quote["LAST"]))
                return {
                    "calculated": {
                        **calculator,
                        "TRADEDATE": older.isoformat(),
                        "SETTLEDATE": older.isoformat(),
                    }
                }
            return await recorded_get(path, **params)

        monkeypatch.setattr(moex, "get", get)
        result = await MoexBondDataProvider(moex, clock=lambda: NOW).get_best_quote(RUB_ISIN, DAY)
    assert result.lag == 2
    assert result.bond.quote_as_of_date == older
    if floating_without_maturity:
        assert result.bond.coupon_type is CouponType.FLOATING
        assert result.bond.accrued_per_bond == Decimal("10.25")
        assert result.bond.settlement_date is None
    else:
        assert result.bond.risk_as_of_date == older
    assert result.bond.fetched_at == NOW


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
        day, until = await provider.get_market_context()
        assert day == DAY - timedelta(days=1)
        if closed:
            assert until == datetime.combine(DAY + timedelta(days=1), time(), MOSCOW)
        elif before_open:
            assert until == datetime.combine(DAY, time(6, 20), MOSCOW)
        else:
            assert until == now + timedelta(minutes=15)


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
