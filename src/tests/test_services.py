from unittest.mock import patch

import pytest
import requests

from src.services.exchange_client import ExchangeClient


@pytest.mark.parametrize("code", [400, 503])
@patch("src.services.exchange_client.requests.get")
def test_exchange_http_error_does_not_read_rate(get, code):
    get.return_value.raise_for_status.side_effect = requests.HTTPError(str(code))
    assert ExchangeClient().get_exchange_rate("EUR", "RUB") is None
    get.return_value.json.assert_not_called()


@patch("src.services.exchange_client.time.sleep")
@patch("src.services.exchange_client.requests.get")
def test_exchange_recovers_after_timeout(get, sleep):
    response = get.return_value
    response.json.return_value = {"rates": {"RUB": 95.5}}
    get.side_effect = [requests.Timeout(), response]
    client = ExchangeClient("https://rates.example.test")
    assert client.get_exchange_rate("EUR", "RUB") == 95.5
    assert get.call_count == 2
    sleep.assert_called_once_with(1)
