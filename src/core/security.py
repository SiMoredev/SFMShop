import uuid
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt

from src.core.config import settings

if not settings.jwt_secret or not settings.jwt_secret.strip():
    raise ValueError("Для запуска API необходимо задать JWT_SECRET")

JWT_SECRET = settings.jwt_secret


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()

def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode(), hashed.encode())

def _create_token(user_id: int, token_type: str, ttl: timedelta) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),   # PyJWT требует, чтобы sub был строкой
        "type": token_type,    # "access" или "refresh"
        "jti": str(uuid.uuid4()),
        "iat": now,
        "exp": now + ttl,      # TTL: после этого момента токен недействителен
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=settings.jwt_algorithm)


def create_access_token(user_id: int) -> str:
    return _create_token(user_id, "access", timedelta(minutes=settings.access_token_ttl_minutes))


def create_refresh_token(user_id: int) -> str:
    return _create_token(user_id, "refresh", timedelta(days=settings.refresh_token_ttl_days))


def decode_token(token: str, expected_type: str) -> dict:
    """Проверить подпись, срок и тип токена. Вернуть user_id или бросить jwt.InvalidTokenError."""
    payload = jwt.decode(token, JWT_SECRET, algorithms=[settings.jwt_algorithm])
    if payload.get("type") != expected_type:
        raise jwt.InvalidTokenError("Неверный тип токена")
    return payload