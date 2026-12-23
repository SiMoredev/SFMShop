# Файл src/dependencies.py
from collections.abc import AsyncGenerator
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from openai import AsyncOpenAI
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.core.config import settings
from src.core.security import decode_token
from src.database.models import User
from src.repositories.order_repository import OrderRepository
from src.repositories.outbox_repository import OutboxRepository
from src.repositories.product_repository import ProductRepository
from src.repositories.user_repository import UserRepository
from src.services.cache_service import CacheService
from src.services.order_service import OrderService
from src.services.payment_service import PaymentService
from src.services.product_service import ProductService
from src.services.user_service import UserService

bearer_scheme = HTTPBearer()

engine = create_async_engine(
    settings.async_database_url,
    pool_size=settings.db_pool_size,
    max_overflow=settings.db_pool_max_size - settings.db_pool_size,
    pool_pre_ping=True,
)

async_session = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """Сессия БД с автоматическим закрытием."""
    async with async_session() as session, session.begin():
        yield session

async def get_user_repository(session: Annotated[AsyncSession, Depends(get_session, scope="function")]) -> UserRepository:
    """Репозиторий пользователей"""
    return UserRepository(session)

async def get_product_repository(session: Annotated[AsyncSession, Depends(get_session, scope="function")]) -> ProductRepository:
    """Репозиторий товаров"""
    return ProductRepository(session)

async def get_order_repository(session: Annotated[AsyncSession, Depends(get_session, scope="function")]) -> OrderRepository:
    """Репозиторий заказов"""
    return OrderRepository(session)

async def get_outbox_repository(session: Annotated[AsyncSession, Depends(get_session, scope="function")]) -> OutboxRepository:
    """Репозиторий задач для брокеров"""
    return OutboxRepository(session)

async def get_cache_service() -> CacheService:
    """Сервис кеширования Redis"""
    return CacheService()

async def get_user_service(
        user_repo: Annotated[UserRepository, Depends(get_user_repository)],
        cache: Annotated[CacheService, Depends(get_cache_service)],
        ) -> UserService:
    return UserService(user_repo=user_repo, cache=cache)

async def get_product_service(
    product_repo: Annotated[ProductRepository, Depends(get_product_repository)],
    cache: Annotated[CacheService, Depends(get_cache_service)]
    ) -> ProductService:
    return ProductService(product_repo=product_repo, cache=cache)

async def get_order_service(
    order_repo: Annotated[OrderRepository, Depends(get_order_repository)],
    product_repo: Annotated[ProductRepository, Depends(get_product_repository)],
    outbox_repo: Annotated[OutboxRepository, Depends(get_outbox_repository)],
    ) -> OrderService:
    """Сервис заказов со всеми зависимостями."""
    return OrderService(order_repo=order_repo, product_repo=product_repo, outbox_repo=outbox_repo)

async def get_payment_service(
    order_repo: Annotated[OrderRepository, Depends(get_order_repository)],
    user_repo: Annotated[UserRepository, Depends(get_user_repository)]
    ) -> PaymentService:
    return PaymentService(order_repo=order_repo, user_repo=user_repo)

async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(bearer_scheme)],
    user_repo: Annotated[UserRepository, Depends(get_user_repository)],
    cache: Annotated[CacheService, Depends(get_cache_service)]
    ) -> User:
    """Достать пользователя из заголовка Authorization: Bearer <access_token>."""
    try:
        payload = decode_token(credentials.credentials, expected_type="access")
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=401,
            detail="Недействительный или истёкший токен",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if await cache.is_blacklisted(payload["jti"]):
        raise HTTPException(status_code=401, detail="Токен отозван")
    user = await user_repo.get_by_id(int(payload["sub"]))
    if user is None:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    return user

async def get_llm_client():
    async with AsyncOpenAI(
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        max_retries=settings.llm_max_retries,
    ) as client:
        yield client