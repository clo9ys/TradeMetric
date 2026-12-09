"""Выгрузка реальных флоатеров RUB и закреплённых fixed CNY из MOEX ISS."""

import argparse
import asyncio
import csv
import hashlib
import io
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx

from app.config import get_settings
from app.domain.enums import CouponType, MarketDataSource
from app.domain.errors import MarketDataError
from app.domain.market_data import NormalizedBondData
from app.providers.csv import OPTIONAL_COLUMNS, REQUIRED_COLUMNS, CsvBondDataProvider
from app.providers.moex import normalize_moex_bond
from app.providers.moex_http import MoexClient, moex_ssl_context, records
from app.services.market_data import MOSCOW

ISS = "https://iss.moex.com/iss"
MARKET_URL = f"{ISS}/engines/stock/markets/bonds/securities.json"
FLOATING = "Облигация с плавающим купоном"
FIXED_DETAILS = "Фиксированный с известными купонами"
CALCULATOR_URL = f"{ISS}/apps/bondization/yieldscalculator"
FIXED_CNY_ISINS = ("RU000A10GEU5", "RU000A1054W1", "RU000A10CP52")


def _normalize_for_csv(*args, **kwargs):
    # Сохраняем контракт экспортёра: непригодная запись исключается из подборки.
    try:
        return normalize_moex_bond(*args, **kwargs)
    except MarketDataError as error:
        raise ValueError(str(error)) from error


def normalize_floater(
    security: dict,
    quote: dict,
    description: dict,
    issuer: dict,
    *,
    trade_date: date,
    fetched_at: datetime,
) -> NormalizedBondData:
    """Общая нормализация MOEX с прежним контрактом исторического CSV."""
    from dataclasses import replace

    if security.get("FACEUNIT") != "SUR" or security.get("CURRENCYID") != "SUR":
        raise ValueError("Эта CSV-подборка содержит только рублёвые флоатеры")
    if security.get("BONDTYPE") != FLOATING or description.get("BOND_TYPE") != FLOATING:
        raise ValueError("Неверный тип купона")
    bond = _normalize_for_csv(
        security,
        quote,
        description,
        issuer,
        trade_date=trade_date,
        fetched_at=fetched_at,
    )
    return replace(
        bond,
        source=MarketDataSource.CSV,
        accrued_per_bond=None,
        accrued_as_of_date=None,
        settlement_date=None,
        board_id=None,
    )


def normalize_fixed(
    security: dict,
    quote: dict,
    description: dict,
    issuer: dict,
    calculated: dict,
    *,
    trade_date: date,
    fetched_at: datetime,
) -> NormalizedBondData:
    """Тот же нормализатор fixed, сохранён формат первоначальной CSV-выгрузки."""
    from dataclasses import replace

    if security.get("FACEUNIT") != "CNY" or calculated.get("SETTLEDATE") != trade_date.isoformat():
        raise ValueError("Эта CSV-подборка содержит fixed CNY с оценкой T+0")
    bond = _normalize_for_csv(
        security,
        quote,
        description,
        issuer,
        calculated=calculated,
        trade_date=trade_date,
        fetched_at=fetched_at,
    )
    return replace(
        bond,
        source=MarketDataSource.CSV,
        settlement_date=None,
        board_id=None,
        quote_source=(
            f"MOEX ISS {security['BOARDID']}; yieldscalculator "
            f"BY_PRICE_TO_MATURITY; valuation={trade_date}"
        ),
    )


async def export_csv(
    output: Path,
    count: int,
    client: httpx.AsyncClient,
    *,
    add_fixed: bool = False,
) -> dict:
    http = MoexClient(client)

    async def fetch(url: str, **params) -> dict:
        if not url.startswith(ISS + "/"):
            raise ValueError("Неизвестный адрес MOEX")
        return await http.get(url[len(ISS) :], **params)

    document = await fetch(MARKET_URL)
    fetched_at = datetime.now(UTC)
    trade_date = date.fromisoformat(records(document, "dataversion")[0]["trade_date"])
    if trade_date > fetched_at.astimezone(MOSCOW).date():
        raise ValueError("Биржа вернула будущую дату торгов")
    quotes = {(q["SECID"], q["BOARDID"]): q for q in records(document, "marketdata")}
    securities = records(document, "securities")
    candidates = []
    for security in securities:
        quote = quotes.get((security["SECID"], security["BOARDID"]))
        if (
            security["BOARDID"] in ("TQCB", "TQOB")
            and security["BONDTYPE"] == FLOATING
            and security["FACEUNIT"] == security["CURRENCYID"] == "SUR"
            and quote
            and quote["LAST"] is not None
            and quote["NUMTRADES"] > 0
        ):
            candidates.append((security, quote))
    candidates.sort(key=lambda pair: Decimal(str(pair[1].get("VALTODAY") or 0)), reverse=True)
    semaphore = asyncio.Semaphore(4)

    async def complete(security: dict, quote: dict, *, fixed: bool = False):
        async with semaphore:
            secid = security["SECID"]
            details = await fetch(f"{ISS}/securities/{secid}.json")
            description = {row["name"]: row["value"] for row in records(details, "description")}
            search = await fetch(f"{ISS}/securities.json", q=security["ISIN"])
            issuer = next(
                row
                for row in records(search, "securities")
                if row["isin"] == security["ISIN"] and row["secid"] == secid
            )
            calculator_params = {
                "secid": secid,
                "tradedate": trade_date.isoformat(),
                "calc_method": "BY_PRICE_TO_MATURITY",
                "calc_value": str(quote["LAST"]),
            }
            calculation = await fetch(CALCULATOR_URL, **calculator_params) if fixed else None
            if fixed:
                bond = normalize_fixed(
                    security,
                    quote,
                    description,
                    issuer,
                    calculation["calculated"],
                    trade_date=trade_date,
                    fetched_at=fetched_at,
                )
            else:
                bond = normalize_floater(
                    security,
                    quote,
                    description,
                    issuer,
                    trade_date=trade_date,
                    fetched_at=fetched_at,
                )
            evidence = {
                "security": security,
                "quote": quote,
                "description": description,
                "issuer": issuer,
                "urls": [
                    MARKET_URL,
                    f"{ISS}/securities/{secid}.json",
                    f"{ISS}/securities.json?q={security['ISIN']}",
                ],
            }
            if fixed:
                evidence["calculation"] = calculation
                evidence["calculation_request"] = calculator_params
                evidence["urls"].append(CALCULATOR_URL)
            return bond, evidence

    selected: dict[str, tuple[NormalizedBondData, dict]] = {}
    floating_downloaded_at = fetched_at
    if add_fixed:
        previous_metadata = json.loads(output.with_suffix(".meta.json").read_text(encoding="utf-8"))
        if previous_metadata["market_trade_date"] != trade_date.isoformat():
            raise ValueError("Старый CSV относится к другой дате. Выполните полное обновление.")
        previous_source = json.loads(output.with_suffix(".source.json").read_text(encoding="utf-8"))
        previous = await CsvBondDataProvider(
            output,
            source=MarketDataSource.CSV,
            require_manifest=True,
        ).list_bonds()
        selected = {
            bond.isin: (bond, previous_source[bond.isin])
            for bond in previous
            if bond.coupon_type is CouponType.FLOATING
        }
        if len(selected) != count:
            raise ValueError("Число флоатеров в прежнем CSV отличается от --count")
        floating_downloaded_at = datetime.fromisoformat(previous_metadata["downloaded_at"])
    rejected: list[str] = []
    # Небольшие пачки: не запрашиваем карточки для всех бумаг биржи.
    cursor = 0
    while cursor < len(candidates) and len(selected) < count:
        batch = candidates[cursor : cursor + min(20, count - len(selected))]
        cursor += len(batch)
        results = await asyncio.gather(*(complete(*pair) for pair in batch), return_exceptions=True)
        for pair, result in zip(batch, results, strict=True):
            if isinstance(result, BaseException):
                rejected.append(f"{pair[0]['ISIN']}: {type(result).__name__}: {result}")
            else:
                bond, evidence = result
                selected.setdefault(bond.isin, (bond, evidence))
        if len(selected) == count:
            break
    if len(selected) != count:
        raise ValueError(
            f"Найдено только {len(selected)} полных выпусков из {count}. "
            "Существующий CSV не изменён; пропуски не заполняются синтетическими значениями."
        )
    # Эти fixed-выпуски обновляются при каждом запуске, а не исчезают из CSV завтра.
    for isin in FIXED_CNY_ISINS:
        security = next(
            (row for row in securities if row["ISIN"] == isin and row["BOARDID"] == "TQOY"), None
        )
        if security is None:
            raise ValueError(f"Нет валютного режима TQOY для {isin}; CSV не изменён")
        quote = quotes[(security["SECID"], security["BOARDID"])]
        bond, evidence = await complete(security, quote, fixed=True)
        selected[bond.isin] = bond, evidence
    stream = io.StringIO(newline="")
    columns = sorted(REQUIRED_COLUMNS) + sorted(OPTIONAL_COLUMNS)
    writer = csv.DictWriter(stream, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    for bond, _ in selected.values():
        fields = {
            name: value.value if hasattr(value, "value") else value
            for name in columns
            if (value := getattr(bond, name)) is not None
        }
        writer.writerow(fields)
    csv_bytes = stream.getvalue().encode("utf-8")
    metadata = {
        "source": "MOEX ISS",
        "downloaded_at": min(floating_downloaded_at, fetched_at).isoformat(),
        "updated_at": fetched_at.isoformat(),
        "floating_downloaded_at": floating_downloaded_at.isoformat(),
        "market_trade_date": trade_date.isoformat(),
        "calculation_date": fetched_at.astimezone(MOSCOW).date().isoformat(),
        "count": len(selected),
        "floating_count": count,
        "fixed_isins": list(FIXED_CNY_ISINS),
        "csv_sha256": hashlib.sha256(csv_bytes).hexdigest(),
        "selection": (
            "RUB floating coupon; TQCB/TQOB; turnover descending; "
            "plus pinned fixed CNY issues on TQOY; trades on market_trade_date"
        ),
        "price_method": (
            "dirty amount = nominal on settlement * LAST / 100 + ACCRUEDINT on SETTLEDATE"
        ),
        "risk_method": (
            "floating: 1/COUPONFREQUENCY and 0 (TradeMetric); "
            "fixed: MODIFIEDDURATION and CONVEXITY from MOEX yieldscalculator"
        ),
        "fixed_price_method": (
            "PRICEWACCINT and ACCINT from calculator on TRADEDATE (T+0 valuation)"
        ),
        "rejected": rejected,
    }
    evidence = {isin: value[1] for isin, value in selected.items()}
    output.parent.mkdir(parents=True, exist_ok=True)
    files = {
        output: csv_bytes,
        output.with_suffix(".meta.json"): json.dumps(
            metadata, ensure_ascii=False, indent=2
        ).encode(),
        output.with_suffix(".source.json"): json.dumps(
            evidence, ensure_ascii=False, indent=2, default=str
        ).encode(),
    }
    for path, data in files.items():
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_bytes(data)
        temporary.replace(path)
    return metadata


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--add-fixed",
        action="store_true",
        help="сохранить прежние флоатеры и добавить/обновить три fixed CNY",
    )
    args = parser.parse_args()
    if not 1 <= args.count <= 1000:
        parser.error("--count должен быть в диапазоне 1..1000")
    settings = get_settings()
    output = args.output or settings.resolved_csv_path
    async with httpx.AsyncClient(
        timeout=20, follow_redirects=True, verify=moex_ssl_context()
    ) as client:
        metadata = await export_csv(output, args.count, client, add_fixed=args.add_fixed)
    print(f"Saved {metadata['count']} real ISINs to {output}")
    print(f"Market date: {metadata['market_trade_date']}; updated: {metadata['updated_at']}")


if __name__ == "__main__":
    asyncio.run(main())
