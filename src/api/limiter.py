# Файл src/api/limiter.py
import os

from slowapi import Limiter
from slowapi.util import get_remote_address


# Клиента различаем по IP-адресу
limiter = Limiter(
    key_func=get_remote_address,
    storage_uri=os.getenv(
        "RATE_LIMIT_STORAGE_URI", f"redis://{os.getenv('REDIS_HOST', 'localhost')}:6379/1"
    ),
    headers_enabled=True,
    in_memory_fallback_enabled=True,
)
