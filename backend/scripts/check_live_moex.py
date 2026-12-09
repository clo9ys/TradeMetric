"""Реальная проверка MOEX/ЦБ и повторного расчёта на сохранённых снимках.

python -m scripts.check_live_moex --email your.name@example.com
Сохраняет два расчёта указанного существующего пользователя.
"""

import argparse
import asyncio
import json
import uuid

from sqlalchemy import select

from app.db.models import User
from app.db.uow import UnitOfWork
from app.main import create_app
from app.providers.moex import MoexBondDataProvider
from app.services.calculation import CalculationService, TradeRequest
from app.services.moex_cache import MoexMarketDataService


async def check(email: str, isins: list[str]) -> dict:
    app = create_app()
    async with app.router.lifespan_context(app):
        db = app.state.db
        async with db.session_factory() as session:
            user = await session.scalar(
                select(User).where(User.email == email.lower(), User.is_active.is_(True))
            )
            if user is None:
                raise ValueError("Создайте пользователя: python -m scripts.create_user EMAIL")
        market = MoexMarketDataService(
            db.session_factory,
            MoexBondDataProvider(app.state.moex_http),
            db.fetch_coordinator,
        )
        service = CalculationService(UnitOfWork(db.session_factory), market, fx_cache=app.state.fx)
        first = await service.calculate(
            user.id, [TradeRequest(uuid.uuid4(), isin, 2) for isin in isins]
        )
        first_counts = (app.state.moex_http.request_count, app.state.fx.provider.request_count)
        second = await service.calculate(
            user.id, [TradeRequest(uuid.uuid4(), isin, 3) for isin in isins]
        )
        second_counts = (app.state.moex_http.request_count, app.state.fx.provider.request_count)
        assert first_counts == second_counts, "Повторный расчёт вызвал внешний запрос"
        assert [t.snapshot_id for t in first.trades] == [t.snapshot_id for t in second.trades]
        return {
            "first_calculation_id": str(first.id),
            "second_calculation_id": str(second.id),
            "first_external_requests": {"moex": first_counts[0], "cbr": first_counts[1]},
            "repeat_external_requests": {"moex": 0, "cbr": 0},
            "trades": [
                {
                    "isin": t.isin,
                    "currency": t.currency,
                    "snapshot_id": str(t.snapshot_id),
                    "fx": str(t.fx_rate.rub_per_unit),
                    "fx_effective_date": str(t.fx_rate.effective_date),
                    "fair_value_rub": str(t.metrics.current_fair_value_rub),
                    "dv01_rub": str(t.metrics.dv01_rub),
                }
                for t in first.trades
            ],
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--email", required=True)
    parser.add_argument("--isin", action="append", dest="isins")
    args = parser.parse_args()
    result = asyncio.run(check(args.email, args.isins or ["RU000A1038V6", "RU000A10DQA8"]))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
