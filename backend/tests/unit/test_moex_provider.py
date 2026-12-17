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


@pytest.mark.parametrize(
    ("case", "failure"),
    [
        ("completed", None),
        ("canceled", None),
        ("open", None),
        ("open_archive", None),
        ("missing_deadline", "не указала срок подачи"),
        ("deadline_passed", "Срок подачи заявок истёк"),
        ("missing_coupon", "не указала сумму купона"),
        ("other_offer", "не подтвердила условия ближайшей оферты"),
        ("missing_offer", "не согласуют даты оферты"),
        ("unconfirmed_redemption", "суммы погашений не совпадают"),
    ],
)
async def test_offer_horizon_uses_the_payment_calendar(case, failure, monkeypatch):
    security, quote, description, issuer, _ = fixed_fields()
    quote["LAST"] = "101.5"
    nominal = Decimal(1000)
    maturity = DAY + timedelta(days=180)
    next_coupon = DAY + timedelta(days=20)
    active_offer = case in {"open", "open_archive"}
    historical = case == "open_archive"
    if historical:
        quote.update(CLOSE=quote["LAST"], TRADEDATE=DAY.isoformat())
    horizon = DAY + timedelta(
        days=30
        if active_offer or case in {"canceled", "missing_deadline", "deadline_passed"}
        else -10
    )
    security.update(
        MATDATE=maturity.isoformat(),
        PUTOPTIONDATE=horizon.isoformat(),
        BONDSUBTYPE="До оферты (put)",
        COUPON_DETAILS="Фиксированный с неизвестными купонами",
        FACEVALUE=nominal,
        FACEVALUEONSETTLEDATE=nominal,
        ACCRUEDINT="10.25",
    )
    issue = {"isin": RUB_ISIN, "secid": security["SECID"], "faceunit": "RUB"}
    entry = {
        **issue,
        "offerdate": horizon.isoformat(),
        "offertype": "Оферта (отменена)" if case == "canceled" else "Оферта",
        "offerdateend": (horizon - timedelta(days=7)).isoformat(),
        "price": 100,
        "facevalue": nominal,
    }
    if case == "missing_deadline":
        entry["offerdateend"] = None
    if case == "deadline_passed":
        entry["offerdateend"] = (DAY - timedelta(days=1)).isoformat()

    def coupon(start, end, value):
        return {
            **issue,
            "startdate": start.isoformat(),
            "coupondate": end.isoformat(),
            "recorddate": (end - timedelta(days=1)).isoformat(),
            "value": value,
        }

    schedule = {
        "amortizations": [
            {
                **issue,
                "amortdate": maturity.isoformat(),
                "value": 999 if case == "unconfirmed_redemption" else nominal,
            }
        ],
        "coupons": [
            coupon(DAY, next_coupon, "20"),
            coupon(
                next_coupon, maturity, None if case == "missing_coupon" or active_offer else "25"
            ),
        ],
        "offers": [] if case == "missing_offer" else [entry],
    }
    if case == "other_offer":
        schedule["offers"].append({**entry, "offerdate": (DAY + timedelta(days=45)).isoformat()})
    fixture = RecordedMoex()
    async with httpx.AsyncClient(transport=httpx.MockTransport(fixture)) as client:
        provider = MoexBondDataProvider(MoexClient(client), clock=lambda: NOW)
        monkeypatch.setattr(provider, "_payment_schedule", AsyncMock(return_value=schedule))
        if failure:
            with pytest.raises(
                (IncompleteMarketDataError, UnsupportedInstrumentError), match=failure
            ):
                await provider._with_price(security, quote, description, issuer, DAY)
        else:
            bond = await provider._with_price(
                security, quote, description, issuer, DAY, historical=historical
            )
            assert bond.offer_date_used == (horizon if active_offer else None)
            if historical:
                assert bond.settlement_date is None
                assert bond.accrued_as_of_date == DAY
                bond.validate_freshness(calculation_date=DAY, last_trading_date=DAY)
            assert bond.accrued_per_bond == Decimal("10.25")
            assert bond.quote_value == nominal * Decimal(str(quote["LAST"])) / 100 + Decimal(
                "10.25"
            )
            assert bond.modified_duration > 0 and bond.convexity > 0
            risk_source = "риск к оферте" if active_offer else "риск к погашению"
            assert risk_source in bond.quote_source
    assert fixture.calls == []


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


async def test_archive_uses_market_sessions_and_passes_that_price_and_date_to_calculator(
    monkeypatch,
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
    assert result.bond.quote_as_of_date == result.bond.risk_as_of_date == older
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
