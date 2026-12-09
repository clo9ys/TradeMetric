"""HTTPS MOEX: дополнительный CA действует только для клиента Биржи."""

import asyncio
import hashlib
import logging
import ssl
from pathlib import Path
from time import perf_counter

import httpx

from app.domain.errors import IncompleteMarketDataError, ProviderUnavailableError

ISS = "https://iss.moex.com/iss"
CA_SHA256 = "d26d2d0231b7c39f92cc738512ba54103519e4405d68b5bd703e9788ca8ecf31"
logger = logging.getLogger(__name__)


def moex_ssl_context() -> ssl.SSLContext:
    pem = (Path(__file__).parent / "certs/russian_trusted_root_ca.pem").read_text("ascii")
    if hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest() != CA_SHA256:
        raise RuntimeError("Изменён сертификат MOEX: проверьте официальный источник")
    context = ssl.create_default_context()
    context.load_verify_locations(cadata=pem)
    return context


class MoexClient:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client
        self.request_count = 0

    async def get(self, path: str, **params: object) -> dict:
        for attempt in range(3):
            self.request_count += 1
            logger.info("provider_request source=moex path=%s attempt=%s", path, attempt + 1)
            try:
                started = perf_counter()
                response = await self.client.get(ISS + path, params={"iss.meta": "off", **params})
                logger.info(
                    "provider_response source=moex path=%s status=%s duration_ms=%.1f",
                    path,
                    response.status_code,
                    (perf_counter() - started) * 1000,
                )
                if response.status_code == 429 or response.status_code >= 500:
                    if attempt < 2:
                        await asyncio.sleep(0.2 * (attempt + 1))
                        continue
                response.raise_for_status()
            except (httpx.TimeoutException, httpx.NetworkError) as error:
                if attempt < 2:
                    await asyncio.sleep(0.2 * (attempt + 1))
                    continue
                raise ProviderUnavailableError(
                    "MOEX недоступна: проверьте сеть и сертификаты"
                ) from error
            except httpx.HTTPError as error:
                raise ProviderUnavailableError("MOEX вернула ошибку HTTP") from error
            try:
                document = response.json(parse_float=str)
                if not isinstance(document, dict):
                    raise ValueError("Не объект")
                return document
            except (ValueError, TypeError) as error:
                raise IncompleteMarketDataError("MOEX вернула некорректный JSON") from error
        raise ProviderUnavailableError("MOEX недоступна")


def records(document: dict, block: str) -> list[dict]:
    try:
        table = document[block]
        return [dict(zip(table["columns"], row, strict=True)) for row in table["data"]]
    except (KeyError, TypeError, ValueError) as error:
        raise IncompleteMarketDataError(f"MOEX: отсутствует корректный блок {block}") from error
