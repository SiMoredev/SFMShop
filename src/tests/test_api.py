import json
from contextlib import asynccontextmanager
from decimal import Decimal
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, Mock, create_autospec, patch

import pytest
from fastapi.testclient import TestClient
from limits.storage import MemoryStorage
from limits.strategies import FixedWindowRateLimiter

from src.api import main
from src.core.exceptions import (
    InsufficientFundsError,
    InsufficientStockError,
    NotUniqueEmailError,
)
from src.database.models import Order, OrderItems, Product, User
from src.dependencies import (
    get_cache_service,
    get_llm_client,
    get_order_repository,
    get_order_service,
    get_payment_service,
    get_product_service,
    get_user_repository,
    get_user_service,
)
from src.repositories.order_repository import OrderRepository
from src.repositories.product_repository import ProductRepository
from src.repositories.user_repository import UserRepository
from src.schemas.product import ProductCreate, ProductUpdate
from src.services.cache_service import CacheService
from src.services.order_service import OrderService
from src.services.payment_service import PaymentService
from src.services.product_service import ProductService
from src.services.user_service import UserService


@asynccontextmanager
async def noop_lifespan(app):
    yield


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main.app.router, "lifespan_context", noop_lifespan)
    monkeypatch.setattr(main.app, "dependency_overrides", {})
    monkeypatch.setattr(main.limiter, "enabled", False)
    monkeypatch.setattr(main, "save_log", Mock())
    with TestClient(main.app) as client:
        yield client


@pytest.fixture
def user():
    return User(id=1, name="Anna", email="anna@example.com")


@pytest.fixture
def user_service(user):
    service = create_autospec(UserService, instance=True)
    service.user_repo = create_autospec(UserRepository, instance=True)
    cast(AsyncMock, service.user_repo.get_by_id).return_value = user
    cast(AsyncMock, service.create_user).return_value = user
    cast(AsyncMock, service.authenticate).return_value = user
    cast(AsyncMock, service.get_user_by_id).return_value = user
    main.app.dependency_overrides[get_user_service] = lambda: service
    main.app.dependency_overrides[get_user_repository] = lambda: service.user_repo
    return service


@pytest.fixture
def cache():
    cache = create_autospec(CacheService, instance=True)
    cast(AsyncMock, cache.is_blacklisted).return_value = False
    main.app.dependency_overrides[get_cache_service] = lambda: cache
    return cache


@pytest.fixture
def auth_headers(client, user_service, cache):
    response = client.post(
        "/auth/login",
        json={"email": "anna@example.com", "password": "valid123"},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def order_service():
    service = create_autospec(OrderService, instance=True)
    main.app.dependency_overrides[get_order_service] = lambda: service
    return service


@pytest.fixture
def order():
    return Order(
        id=42, user_id=1, total=Decimal("300.00"), status="pending",
        order_items=[OrderItems(product_id=2, quantity=2, price=Decimal("150.00"))],
    )


@pytest.fixture
def product_service(client):
    service = create_autospec(ProductService, instance=True)
    main.app.dependency_overrides[get_product_service] = lambda: service
    return service


@patch("src.api.routes.products.save_log")
def test_create_product(save_log: Mock, client, product_service):
    payload = {"name": "Bread", "price": "150.00", "stock": 10}
    add_product = cast(AsyncMock, product_service.add_product)
    add_product.return_value = Product(id=7, name="Bread", price=Decimal("150.00"), stock=10)

    response = client.post("/products/", json=payload)

    assert response.status_code == 201
    assert response.json() == {"id": 7, **payload}
    add_product.assert_awaited_once_with(ProductCreate(**payload))
    save_log.assert_called_once_with({
        "type": "event",
        "event": "product_created",
        "product_id": 7,
        "price": 150.0,
        "stock": 10,
    })


@patch("src.api.routes.products.save_log")
def test_create_product_rejects_zero_price(save_log: Mock, client, product_service):
    response = client.post("/products/", json={"name": "Bread", "price": 0, "stock": 10})

    assert response.status_code == 422
    cast(AsyncMock, product_service.add_product).assert_not_awaited()
    save_log.assert_not_called()


def test_list_and_read_products(client, product_service):
    product = {"id": 2, "name": "Bread", "price": "150.00", "stock": 10}
    get_products = cast(AsyncMock, product_service.get_products)
    get_products.return_value = [product]
    cast(AsyncMock, product_service.get_product).side_effect = [product, None]

    response = client.get("/products/?skip=5&limit=2")
    assert response.status_code == 200
    assert response.json() == [product]
    get_products.assert_awaited_once_with(5, 2)
    assert client.get("/products/2").json() == product
    assert client.get("/products/99").status_code == 404


def test_update_product(client, product_service):
    payload = {"name": "Bread", "price": "150.00", "stock": 10}
    cast(AsyncMock, product_service.get_product).return_value = {"id": 2}

    response = client.put("/products/2", json=payload)

    assert response.status_code == 200
    assert response.json()["id"] == 2
    cast(AsyncMock, product_service.update_product).assert_awaited_once_with(
        2, ProductUpdate(**payload)
    )


def test_update_missing_product(client, product_service):
    cast(AsyncMock, product_service.get_product).return_value = None

    response = client.put("/products/99", json={"name": "Bread", "price": 150, "stock": 10})

    assert response.status_code == 404
    cast(AsyncMock, product_service.update_product).assert_not_awaited()


@pytest.mark.parametrize("deleted, expected_status", [(True, 204), (False, 404)])
def test_delete_product(client, product_service, deleted, expected_status):
    delete_product = cast(AsyncMock, product_service.delete_product)
    delete_product.return_value = deleted

    response = client.delete("/products/2")

    assert response.status_code == expected_status
    if deleted:
        assert response.content == b""
    delete_product.assert_awaited_once_with(2)


@pytest.mark.parametrize(
    "path, status_code", [("/users/", 200), ("/auth/register", 201)]
)
def test_create_and_read_user(client, user_service, user, path, status_code):
    payload = {"name": user.name, "email": user.email, "password": "valid123"}
    expected = {"id": user.id, "name": user.name, "email": user.email}
    response = client.post(path, json=payload)
    assert response.status_code == status_code
    assert response.json() == expected
    assert client.get("/users/1").json() == expected
    cast(AsyncMock, user_service.create_user).assert_awaited_once_with(**payload)


def test_register_rejects_duplicate_email(client, user_service):
    cast(AsyncMock, user_service.create_user).side_effect = NotUniqueEmailError("Email занят")
    response = client.post(
        "/auth/register",
        json={"name": "Anna", "email": "anna@example.com", "password": "valid123"},
    )
    assert response.status_code == 409


def test_login_rejects_invalid_password(client, user_service):
    cast(AsyncMock, user_service.authenticate).return_value = None
    response = client.post(
        "/auth/login", json={"email": "anna@example.com", "password": "incorrect"}
    )
    assert response.status_code == 401


def test_me_checks_token_revocation(client, auth_headers, cache):
    assert client.get("/auth/me", headers=auth_headers).json()["id"] == 1
    cast(AsyncMock, cache.is_blacklisted).return_value = True
    assert client.get("/auth/me", headers=auth_headers).status_code == 401


def test_refresh_rotates_tokens_and_logout_uses_current_token(client, user_service):
    login = client.post(
        "/auth/login",
        json={"email": "anna@example.com", "password": "valid123"},
    )
    old_tokens = login.json()
    response = client.post(
        "/auth/refresh", json={"refresh_token": old_tokens["refresh_token"]}
    )
    assert response.status_code == 200
    token = response.json()["access_token"]
    assert token != old_tokens["access_token"]

    response = client.post("/auth/logout", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 204
    logout = cast(AsyncMock, user_service.logout)
    logout.assert_awaited_once()
    assert logout.await_args_list[-1].args[0]["sub"] == "1"


def test_create_order_requires_authentication(client, order_service):
    response = client.post("/orders/", json={"product_id": 2, "quantity": 2})

    assert response.status_code == 401
    cast(AsyncMock, order_service.create_order).assert_not_awaited()


def test_create_order_uses_authenticated_user(client, auth_headers, order_service, order):
    create_order = cast(AsyncMock, order_service.create_order)
    create_order.return_value = order

    response = client.post(
        "/orders/", headers=auth_headers, json={"user_id": 99, "product_id": 2, "quantity": 2}
    )

    assert response.status_code == 201
    assert response.json()["user_id"] == 1
    create_order.assert_awaited_once_with(user_id=1, product_id=2, quantity=2)


@pytest.mark.parametrize(
    "error, expected",
    [(ValueError("Товар не найден"), 404), (InsufficientStockError("Нет остатка"), 409)],
)
def test_create_order_maps_service_errors(client, auth_headers, order_service, error, expected):
    cast(AsyncMock, order_service.create_order).side_effect = error
    response = client.post("/orders/", headers=auth_headers, json={"product_id": 2, "quantity": 2})
    assert response.status_code == expected
    assert response.json()["detail"] == str(error)


def test_create_order_rejects_invalid_quantity(client, auth_headers, order_service):
    response = client.post("/orders/", headers=auth_headers, json={"product_id": 2, "quantity": 0})
    assert response.status_code == 422
    cast(AsyncMock, order_service.create_order).assert_not_awaited()


def test_create_and_read_authenticated_order(client, auth_headers, order_service, order):
    cast(AsyncMock, order_service.create_order).return_value = order
    get_order = cast(AsyncMock, order_service.get_order)
    get_order.return_value = order
    response = client.post(
        "/orders/", headers=auth_headers, json={"product_id": 2, "quantity": 2}
    )
    assert response.status_code == 201
    assert response.json()["items"] == [{"product_id": 2, "quantity": 2, "price": "150.00"}]
    assert client.get("/orders/42", headers=auth_headers).json() == response.json()
    get_order.assert_awaited_once_with(42, user_id=1)


@pytest.mark.parametrize("action, expected_status", [("process", "processing"), ("cancel", "cancelled")])
def test_order_actions(client, auth_headers, order_service, order, action, expected_status):
    handler = cast(AsyncMock, getattr(order_service, f"{action}_order"))
    order.status = expected_status
    handler.return_value = order
    response = client.post(f"/orders/42/{action}", headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["status"] == expected_status
    handler.assert_awaited_once_with(42, user_id=1)


def test_pay_order_maps_insufficient_funds(client, auth_headers):
    service = create_autospec(PaymentService, instance=True)
    pay_order = cast(AsyncMock, service.pay_order)
    pay_order.side_effect = InsufficientFundsError("Недостаточно средств")
    main.app.dependency_overrides[get_payment_service] = lambda: service
    response = client.post("/orders/42/pay", headers=auth_headers)
    assert response.status_code == 402
    pay_order.assert_awaited_once_with(42, user_id=1)



@pytest.fixture
def llm_client():
    client = Mock()
    client.chat.completions.create = AsyncMock()
    main.app.dependency_overrides[get_llm_client] = lambda: client
    return client


def test_support_returns_order_status_using_llm_response(client, auth_headers, llm_client, order):
    order_repo = create_autospec(OrderRepository, instance=True)
    get_order = cast(AsyncMock, order_repo.get_by_id)
    get_order.return_value = order
    main.app.dependency_overrides[get_order_repository] = lambda: order_repo

    create_completion = cast(AsyncMock, llm_client.chat.completions.create)
    create_completion.return_value = SimpleNamespace(
        choices=[
            SimpleNamespace(
                finish_reason="stop",
                message=SimpleNamespace(content='{"action": "order", "order_id": 42}'),
            )
        ],
        usage=SimpleNamespace(prompt_tokens=20, completion_tokens=8),
    )

    question = "Какой статус заказа 42?"
    response = client.post(
        "/support/", headers=auth_headers, json={"question": question}
    )

    assert response.status_code == 200
    assert response.json() == {
        "answer": "Статус заказа: pending.",
        "sources": [],
        "handoff": False,
        "input_tokens": 20,
        "output_tokens": 8,
    }
    create_completion.assert_awaited_once()
    user_message = create_completion.await_args_list[-1].kwargs["messages"][-1]
    assert user_message["role"] == "user"
    assert json.loads(user_message["content"]) == {"question": question}
    get_order.assert_awaited_once_with(42)


def test_get_user_returns_429_after_ten_requests(client, user_service, monkeypatch):
    monkeypatch.setattr(main.limiter, "enabled", True)
    monkeypatch.setattr(main.limiter, "_limiter", FixedWindowRateLimiter(MemoryStorage()))
    monkeypatch.setattr(main.limiter, "_storage_dead", False)

    for _ in range(10):
        response = client.get("/users/1")
        assert response.status_code == 200
        assert response.headers["X-RateLimit-Limit"] == "10"

    response = client.get("/users/1")
    assert response.status_code == 429
    assert response.headers["X-RateLimit-Remaining"] == "0"
    assert cast(AsyncMock, user_service.user_repo.get_by_id).await_count == 10


@patch.object(ProductRepository, "get_list", return_value=[])
def test_empty_catalog_is_cached(get_list: AsyncMock, client, cache):
    cast(AsyncMock, cache.get_products_page).return_value = None
    response = client.get("/products/?skip=4&limit=2")
    assert response.status_code == 200
    assert response.json() == []
    get_list.assert_awaited_once_with(skip=4, limit=2)
    cast(AsyncMock, cache.set_products).assert_awaited_once_with([], limit=2, offset=4)


@patch.object(ProductRepository, "get_by_id", return_value=None)
@patch.object(OrderRepository, "create")
def test_missing_product_prevents_order_creation(
    create: AsyncMock, get_by_id: AsyncMock, client, auth_headers
):
    response = client.post("/orders/", headers=auth_headers, json={"product_id": 404, "quantity": 1})
    assert response.status_code == 404
    get_by_id.assert_awaited_once_with(404, for_update=True)
    create.assert_not_awaited()


def test_support_keeps_authenticated_owner(client, auth_headers, llm_client, order):
    repo = create_autospec(OrderRepository, instance=True)
    get_by_id = cast(AsyncMock, repo.get_by_id)
    get_by_id.return_value = order
    main.app.dependency_overrides[get_order_repository] = lambda: repo
    create = cast(AsyncMock, llm_client.chat.completions.create)
    plan = {"action": "order", "order_id": 42}
    create.side_effect = [
        SimpleNamespace(
            choices=[SimpleNamespace(
                finish_reason="stop", message=SimpleNamespace(content=json.dumps(data))
            )],
            usage=SimpleNamespace(prompt_tokens=5, completion_tokens=3),
        )
        for data in ({**plan, "user_id": 99}, plan)
    ]
    path = "/support/"
    payload = {"question": "Статус заказа 42?"}
    rejected = client.post(path, headers=auth_headers, json=payload)
    assert rejected.status_code == 200
    assert rejected.json()["handoff"] is True
    get_by_id.assert_not_awaited()
    accepted = client.post(path, headers=auth_headers, json=payload)
    assert accepted.json()["answer"] == "Статус заказа: pending."
    get_by_id.assert_awaited_once_with(42)
