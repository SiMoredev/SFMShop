import importlib
from typing import cast
from unittest.mock import AsyncMock, MagicMock, Mock

import aiohttp
import httpx
import pytest
import requests


@pytest.fixture
def exchange(monkeypatch):
    response = Mock()
    cast(Mock, response.json).return_value = {"rates": {"RUB": 90}}
    http = MagicMock()
    http.__aenter__.return_value = http
    http.get = AsyncMock(return_value=response)
    monkeypatch.setattr(httpx, "AsyncClient", lambda: http)
    get = Mock(return_value=response)
    monkeypatch.setattr(requests, "get", get)
    module = importlib.import_module("src.services.exchange_client")
    monkeypatch.setattr(module.time, "sleep", Mock())
    return module, response, http, get


def test_exchange_returns_rate_and_handles_missing_currency(exchange):
    module, _, _, request_get = exchange
    get = cast(Mock, request_get)
    client = module.ExchangeClient("https://example.test")
    assert client.get_exchange_rate("USD", "RUB") == 90
    get.assert_called_once_with("https://example.test/USD", timeout=5)
    assert client.get_exchange_rate("USD", "JPY") is None


@pytest.mark.parametrize("error, tries", [(requests.Timeout, 3), (requests.ConnectionError, 3), (requests.RequestException, 1)])
def test_exchange_retries_transient_errors(exchange, error, tries):
    module, _, _, request_get = exchange
    get = cast(Mock, request_get)
    get.side_effect = error
    assert module.ExchangeClient().get_exchange_rate("USD", "RUB") is None
    assert get.call_count == tries


@pytest.mark.anyio
async def test_async_exchange_retries_and_reads_json(exchange, monkeypatch):
    module, response, http, _ = exchange
    monkeypatch.setattr(module.asyncio, "sleep", AsyncMock())
    get = cast(AsyncMock, http.get)
    get.side_effect = [httpx.ReadTimeout("slow"), response, response]
    client = module.AsyncExchangeClient()
    assert await client.get_exchange_rate("USD", "RUB") == 90
    assert await client.get_exchange_rate("USD", "JPY") is None
    get.side_effect = httpx.ConnectError("offline")
    assert await client.get_exchange_rate("USD", "RUB") is None
    get.side_effect = httpx.ReadTimeout("slow")
    assert await client.get_exchange_rate("USD", "RUB") is None
    get.side_effect = requests.RequestException("invalid response")
    assert await client.get_exchange_rate("USD", "RUB") is None


def test_multi_exchange_falls_back_to_second_provider(exchange):
    _, response, _, request_get = exchange
    get = cast(Mock, request_get)
    module = importlib.import_module("src.services.multi_exchange_client")
    get.reset_mock()
    get.side_effect = [requests.Timeout, requests.Timeout, response]
    client = module.MultiExchangeClient(["https://a.test", "https://b.test"])
    assert client.get_exchange_rate("USD", "RUB") == 90
    assert get.call_args_list[-1].args[0] == "https://b.test/USD"
    get.side_effect = [requests.RequestException, response]
    assert client.get_exchange_rate("USD", "JPY") is None


@pytest.fixture
def async_service(exchange, monkeypatch):
    module = importlib.import_module("src.services.async_service")
    session = MagicMock()
    session.__aenter__.return_value = session
    response = cast(Mock, session.get).return_value.__aenter__.return_value
    response.status = 200
    response.json = AsyncMock(return_value={"id": 42})
    monkeypatch.setattr(module.aiohttp, "ClientSession", lambda: session)
    return module, session, response


@pytest.mark.anyio
async def test_async_http_helpers(async_service):
    module, session, response = async_service
    url = "https://example.test"
    assert await module.fetch_url_async(url) == {"id": 42}
    assert await module.fetch_order_details_async(42) == {"id": 42}
    assert await module.compare_parallel_and_sequential([url, url]) == [{"id": 42}] * 2
    response.status = 404
    assert await module.fetch_multiple_urls_async([url]) == [None]
    assert await module.fetch_url_async(url) is None
    assert await module.fetch_order_details_async(42) is None
    cast(Mock, session.get).side_effect = aiohttp.ClientError("offline")
    assert await module.fetch_multiple_urls_async([url]) == [None]
    assert await module.fetch_url_async(url) is None
    assert await module.fetch_order_details_async(42) is None


@pytest.mark.anyio
async def test_async_processing_validates_orders(async_service, monkeypatch):
    module, _, _ = async_service
    session = MagicMock()
    session.__aenter__.return_value = session
    item = Mock(price=10, quantity=2)
    pending = Mock(status="pending", total=20, order_items=[item])
    result = Mock()
    session.execute = AsyncMock(return_value=result)
    monkeypatch.setattr(module, "AsyncSessionLocal", lambda: session)
    scalar_one_or_none = cast(Mock, result.scalar_one_or_none)
    scalar_one_or_none.return_value = pending
    assert await module.process_orders_async([42]) == ["Заказ 42 обработан"]
    await module.reset_statuses([42])
    for order, message in [(None, "не найден"), (Mock(status="paid"), "уже в статусе"),
                           (Mock(status="pending", order_items=[]), "нет позиций")]:
        scalar_one_or_none.return_value = order
        with pytest.raises(ValueError, match=message):
            await module.process_order(42)
    pending.total = 1
    scalar_one_or_none.return_value = pending
    with pytest.raises(ValueError, match="сумма не совпадает"):
        await module.process_order(42)
    assert pending.status == "error"
