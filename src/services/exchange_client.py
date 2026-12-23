
import time

import requests
from requests.exceptions import ConnectionError, RequestException, Timeout

from src.core.config import settings


class ExchangeClient:
    """Клиент для работы с API курсов валют"""

    def __init__(self, base_url: str = settings.exchange_base_url):
        self.base_url = base_url
        self.timeout = settings.http_timeout
        self.max_retries = settings.exchange_max_retries

    def get_exchange_rate(self, base_currency: str, target_currency: str) -> float | None:

        for attempt in range(self.max_retries):
            try:
                response = requests.get(
                    f"{self.base_url}/{base_currency}",
                    timeout=self.timeout
                    )
                response.raise_for_status()
                data = response.json()

                if target_currency in data.get("rates", {}):
                    return data["rates"][target_currency]
                else:
                    print(f"Валюта {target_currency} не найдена")
                    return None
                
            except Timeout:
                if attempt < self.max_retries - 1:
                    delay = 2 ** attempt
                    print(f"Таймаут, повтор через {delay} сек...")
                    time.sleep(delay)
                else:
                    print("Превышено время ожидания после всех попыток")
                    return None

            except ConnectionError:
                if attempt < self.max_retries - 1:
                    delay = 2 ** attempt
                    print(f"Ошибка подключения, повтор через {delay} сек...")
                    time.sleep(delay)
                else:
                    print("Ошибка подключения после всех попыток")
                    return None

            except RequestException as e:
                print(f"Ошибка запроса: {e}")
                return None

        return None


# rate = ExchangeClient().get_exchange_rate("USD", "RUB")
# print(f"Курс USD->RUB: {rate}")

# Дополнение к src/services/exchange_client.py
import asyncio

import httpx
from httpx import HTTPError, TimeoutException


class AsyncExchangeClient:
    """Асинхронный клиент курсов валют"""

    def __init__(self, base_url: str = settings.exchange_base_url):
        self.base_url = base_url
        self.timeout = settings.http_timeout
        self.max_retries = settings.exchange_max_retries

    async def get_exchange_rate(self, base: str, target: str):
        """Получить курс валют с retry и экспоненциальной паузой"""
        # Запрос, разбор ответа, повтор при таймауте
        for attempt in range(self.max_retries):
            try:
                async with httpx.AsyncClient() as client:
                    response = await client.get(
                        url=f"{self.base_url}/{base}",
                        timeout=self.timeout
                        )
                    response.raise_for_status()
                    data = response.json()

                    if target in data.get("rates", {}):
                        return data["rates"][target]
                    else:
                        print(f"Валюта {target} не найдена")
                        return None
                
            except TimeoutException:
                if attempt < self.max_retries - 1:
                    delay = 2 ** attempt
                    print(f"Таймаут, повтор через {delay} сек...")
                    await asyncio.sleep(delay)
                else:
                    print("Превышено время ожидания после всех попыток")
                    return None

            except HTTPError:
                if attempt < self.max_retries - 1:
                    delay = 2 ** attempt
                    print(f"Ошибка подключения, повтор через {delay} сек...")
                    await asyncio.sleep(delay)
                else:
                    print("Ошибка подключения после всех попыток")
                    return None

            except RequestException as e:
                print(f"Ошибка запроса: {e}")
                return None


if __name__ == "__main__":
    rate = asyncio.run(AsyncExchangeClient().get_exchange_rate("USD", "RUB"))
    print(f"Курс USD->RUB: {rate}")
