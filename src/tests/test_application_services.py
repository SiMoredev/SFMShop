import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import cast
from unittest.mock import AsyncMock, Mock, create_autospec

import pytest
from redis.exceptions import ConnectionError

from src.database.models import Product
from src.repositories.product_repository import ProductRepository
from src.repositories.user_repository import UserRepository
from src.schemas.product import ProductCreate
from src.services import user_service
from src.services.cache_service import CacheService
from src.services.product_service import ProductService
from src.services.user_service import UserService


@pytest.mark.anyio
async def test_cache_writes_reads_and_invalidates_products():
    redis = Mock()
    redis.set = AsyncMock()
    redis.get = AsyncMock(side_effect=['{"id": 2}', '[{"id": 2}]', None])
    redis.delete = AsyncMock()

    async def scan_pages(pattern):
        assert pattern == "products:page:*"
        yield "products:page:2:0"

    redis.scan_iter = scan_pages
    cache = CacheService(redis)
    await cache.set_product(2, {"id": 2}, ttl=10)
    await cache.set_products([{"id": 2}], limit=2, offset=0)
    assert redis.set.call_args_list[0].args[0] == "product:2"
    assert redis.set.call_args_list[0].kwargs["ex"] == 10
    assert json.loads(redis.set.call_args_list[-1].args[1]) == [{"id": 2}]
    assert await cache.get_product_by_id(2) == {"id": 2}
    assert await cache.get_products_page(2, 0) == [{"id": 2}]
    assert await cache.get_product_by_id(3) is None
    await cache.invalidate_product_cache(2)
    await cache.invalidate_products_cache()
    assert [call.args[0] for call in redis.delete.await_args_list] == [
        "product:2", "products:page:2:0",
    ]


@pytest.mark.anyio
async def test_cache_handles_connection_failure_and_tracks_revoked_tokens():
    redis = Mock(get=AsyncMock(side_effect=ConnectionError), set=AsyncMock(),
                 exists=AsyncMock(side_effect=[1, 0]))
    cache = CacheService(redis)
    assert await cache.get_product_by_id(1) is None
    await cache.add_to_blacklist("token", 120)
    cast(AsyncMock, redis.set).assert_awaited_once_with("blacklist:token", "1", ex=120)
    assert await cache.is_blacklisted("token")
    assert not await cache.is_blacklisted("other")


@pytest.mark.anyio
async def test_product_service_reads_cache_and_populates_on_miss():
    repo = create_autospec(ProductRepository, instance=True)
    cache = create_autospec(CacheService, instance=True)
    service = ProductService(repo, cache)
    product = Product(id=2, name="Bread", price=Decimal(10), stock=4)
    cached = {"id": 8}
    cast(AsyncMock, cache.get_product_by_id).side_effect = [cached, None, None]
    get_by_id = cast(AsyncMock, repo.get_by_id)
    get_by_id.side_effect = [product, None]
    assert await service.get_product(8) == cached
    get_by_id.assert_not_awaited()
    result = await service.get_product(2)
    assert result is not None
    assert result["stock"] == 4
    cast(AsyncMock, cache.set_product).assert_awaited_once_with(2, result)
    assert await service.get_product(9) is None

    cast(AsyncMock, cache.get_products_page).side_effect = [[], None]
    get_list = cast(AsyncMock, repo.get_list)
    get_list.return_value = [product]
    assert await service.get_products(0, 10) == []
    get_list.assert_not_awaited()
    assert await service.get_products(0, 10) == [result]
    cast(AsyncMock, cache.set_products).assert_awaited_once_with([result], limit=10, offset=0)


@pytest.mark.anyio
async def test_product_service_delegates_mutations_and_search():
    repo = create_autospec(ProductRepository, instance=True)
    service = ProductService(repo, create_autospec(CacheService, instance=True))
    product = ProductCreate(name="Bread", price=Decimal(10), stock=4)
    await service.add_product(product)
    create = cast(AsyncMock, repo.create)
    create.assert_awaited_once()

    new_product = create.await_args_list[0].args[0]

    assert isinstance(new_product, Product)
    assert new_product.name == product.name
    assert new_product.price == product.price
    assert new_product.stock == product.stock

    delete_product = cast(AsyncMock, repo.delete)
    delete_product.return_value = True
    assert await service.delete_product(2) is True
    delete_product.assert_awaited_once_with(2)

    search = cast(AsyncMock, repo.search)
    search.return_value = [new_product]
    assert await service.search_products("Bread", 5, 15) == [new_product]
    search.assert_awaited_once_with(name_query="Bread", min_price=5, max_price=15)


@pytest.mark.anyio
async def test_user_service_creates_authenticates_and_revokes(monkeypatch):
    repo = create_autospec(UserRepository, instance=True)
    cache = create_autospec(CacheService, instance=True)
    service = UserService(repo, cache)
    monkeypatch.setattr(user_service, "hash_password", Mock(return_value="hashed"))
    monkeypatch.setattr(user_service, "verify_password", Mock(side_effect=[True, False]))
    cast(AsyncMock, repo.create).side_effect = lambda record: record
    user = await service.create_user("Anna", "anna@example.com", "password1")
    assert user.hashed_password == "hashed"
    assert user.email == "anna@example.com"
    cast(AsyncMock, repo.get_by_email).side_effect = [user, user, None]
    assert await service.authenticate(user.email, "password1") is user
    assert await service.authenticate(user.email, "wrong") is None
    assert await service.authenticate(user.email, "wrong") is None

    timestamp = int(datetime.now(UTC).timestamp())
    await service.logout({"exp": timestamp - 1, "jti": "expired"})
    add_to_blacklist = cast(AsyncMock, cache.add_to_blacklist)
    add_to_blacklist.assert_not_awaited()
    await service.logout({"exp": timestamp + 120, "jti": "active"})
    token, ttl = add_to_blacklist.await_args_list[-1].args
    assert token == "active" and 0 < ttl <= 120
    cast(AsyncMock, repo.get_by_id).return_value = user
    cast(AsyncMock, repo.get_all).return_value = [user]
    assert await service.get_user_by_id(1) is user
    assert await service.get_users(0, 10) == [user]
