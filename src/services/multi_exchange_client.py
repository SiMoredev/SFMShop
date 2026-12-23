import time

import requests
from requests.exceptions import RequestException, Timeout

from src.core.config import settings


class MultiExchangeClient:
    """Клиент для работы с несколькими API курсов валют"""
    
    def __init__(self, api_urls: list[str]):
        self.api_urls = api_urls
        self.timeout = settings.http_timeout
        self.max_attempts = settings.exchange_fallback_attempts

    def get_exchange_rate(self, base: str, target: str) -> float | None:

        for api_url in self.api_urls:
            print(f"Попытка получить курс из {api_url}")
            for attempt in range(self.max_attempts):
                try:
                    response = requests.get(
                        f"{api_url}/{base}",
                        timeout=self.timeout
                        )
                    response.raise_for_status()
                    data = response.json()

                    if target in data.get("rates", {}):
                        rate = data["rates"][target]
                        print(f"Курс получен из {api_url}: {rate}")
                        return rate
                    else:
                        print(f"Валюта {target} не найдена в {api_url}")
                        break

                except (Timeout, ConnectionError):
                    if attempt < self.max_attempts - 1:
                        delay = 2 ** attempt
                        print(f"Ошибка {api_url}, повтор через {delay} сек...")
                        time.sleep(delay)
                    else:
                        print(f"API {api_url} недоступен, пробуем следующий")
                        break
                
                except RequestException as e:
                        print(f"Ошибка запроса к {api_url}: {e}")
                        break
        print("Все API недоступны")
        return None


if __name__ == "__main__":
    client = MultiExchangeClient([settings.exchange_base_url, *settings.exchange_fallback_urls])
    rate = client.get_exchange_rate("USD", "RUB")
