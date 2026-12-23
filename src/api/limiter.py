# Файл src/api/limiter.py
from slowapi import Limiter
from slowapi.util import get_remote_address

from src.core.config import settings

# Клиента различаем по IP-адресу
limiter = Limiter(
    key_func=get_remote_address,
    storage_uri=settings.rate_limit_storage_uri or settings.redis_url(settings.redis_limiter_db),
    headers_enabled=True,
    in_memory_fallback_enabled=True,
)
