"""Реальные ответы 09.12.2026; тесты никогда не требуют сети."""

import copy
import json
from datetime import datetime
from pathlib import Path

import httpx

FIXTURE = json.loads((Path(__file__).parent / "fixtures/moex_2026_12_09.json").read_text("utf-8"))
NOW = datetime.fromisoformat(FIXTURE["captured_at"])
DAY = NOW.date()
RUB_ISIN = "RU000A1038V6"
CNY_ISIN = "RU000A10DQA8"


class RecordedMoex:
    def __init__(self):
        self.calls = []
        self.fail = False
        self.responses = copy.deepcopy(FIXTURE["responses"])

    def __call__(self, request):
        self.calls.append(request)
        if self.fail:
            return httpx.Response(503)
        for url, document in self.responses.items():
            recorded = httpx.URL(url)
            if recorded.path == request.url.path and dict(recorded.params) == dict(
                request.url.params
            ):
                return httpx.Response(200, json=document)
        if request.url.path.endswith("/markets/bonds/securities.json"):
            document = next(doc for doc in self.responses.values() if "dataversion" in doc)
            return httpx.Response(200, json={"dataversion": document["dataversion"]})
        if request.url.path.endswith("/securities.json"):
            return httpx.Response(
                200, json={"securities": {"columns": ["secid", "isin"], "data": []}}
            )
        raise AssertionError(f"Unexpected MOEX request: {request.url}")
