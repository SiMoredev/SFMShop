import json
from contextlib import asynccontextmanager
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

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
from src.database.models import Order, OrderItems, User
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
    service = Mock(spec=UserService)
    service.user_repo = Mock(spec=UserRepository)
    service.user_repo.get_by_id.return_value = user
    service.create_user.return_value = user
    service.authenticate.return_value = user
    service.get_user_by_id.return_value = user
    main.app.dependency_overrides[get_user_service] = lambda: service
    main.app.dependency_overrides[get_user_repository] = lambda: service.user_repo
    return service


@pytest.fixture
def cache():
    cache = Mock(spec=CacheService)
    cache.is_blacklisted.return_value = False
    main.app.dependency_overrides[get_cache_service] = lambda: cache
    return cache


@pytest.fixture
def auth_headers(client, user_service, cache):
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "anna@example.com", "password": "valid123"},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def order_service():
    service = Mock(spec=OrderService)
    main.app.dependency_overrides[get_order_service] = lambda: service
    return service


@pytest.fixture
def order():
    return Order(
        id=42, user_id=1, total=Decimal("300.00"), status="pending",
        order_items=[OrderItems(product_id=2, quantity=2, price=Decimal("150.00"))],
    )


@patch("src.api.main.save_log")
@patch("src.api.main.add_product", return_value={"id": 7})
def test_create_product(add_product, save_log, client):
    response = client.post("/products", json={"name": "Bread", "price": 150, "stock": 10})
    assert response.status_code == 201
    assert response.json() == {"id": 7}
    add_product.assert_called_once_with("Bread", Decimal(150), 10)
    save_log.assert_called_once_with({
        "type": "event",
        "event": "product_created",
        "product_id": {"id": 7},
        "price": 150.0,
        "stock": 10,
    })


def test_list_and_read_products(client):
    service = Mock(spec=ProductService)
    product = {"id": 2, "name": "Bread", "price": "150.00", "stock": 10}
    service.get_products.return_value = [product]
    service.get_product.side_effect = [product, None]
    main.app.dependency_overrides[get_product_service] = lambda: service

    response = client.get("/api/v1/products/?skip=5&limit=2")
    assert response.status_code == 200
    assert response.json() == [product]
    service.get_products.assert_awaited_once_with(5, 2)
    assert client.get("/api/v1/products/2").json() == product
    assert client.get("/api/v1/products/99").status_code == 404


def test_update_and_delete_product(client, monkeypatch):
    monkeypatch.setattr(main, "get_product_by_id", Mock(side_effect=[{"id": 2}, None]))
    update = Mock()
    delete = Mock(side_effect=[True, False])
    monkeypatch.setattr(main, "update_product", update)
    monkeypatch.setattr(main, "delete_product", delete)
    payload = {"name": "Bread", "price": 150, "stock": 10}

    assert client.put("/products/2", json=payload).status_code == 200
    update.assert_called_once_with(2, "Bread", Decimal(150), 10)
    assert client.put("/products/99", json=payload).status_code == 404
    assert client.delete("/products/2").status_code == 200
    assert client.delete("/products/2").status_code == 404


@pytest.mark.parametrize(
    "path, status_code", [("/api/v1/users/", 200), ("/api/v1/auth/register", 201)]
)
def test_create_and_read_user(client, user_service, user, path, status_code):
    payload = {"name": user.name, "email": user.email, "password": "valid123"}
    expected = {"id": user.id, "name": user.name, "email": user.email}
    response = client.post(path, json=payload)
    assert response.status_code == status_code
    assert response.json() == expected
    assert client.get("/api/v1/users/1").json() == expected
    user_service.create_user.assert_awaited_once_with(**payload)


def test_register_rejects_duplicate_email(client, user_service):
    user_service.create_user.side_effect = NotUniqueEmailError("Email занят")
    response = client.post(
        "/api/v1/auth/register",
        json={"name": "Anna", "email": "anna@example.com", "password": "valid123"},
    )
    assert response.status_code == 409


def test_login_rejects_invalid_password(client, user_service):
    user_service.authenticate.return_value = None
    response = client.post(
        "/api/v1/auth/login", json={"email": "anna@example.com", "password": "incorrect"}
    )
    assert response.status_code == 401


def test_me_checks_token_revocation(client, auth_headers, cache):
    assert client.get("/api/v1/auth/me", headers=auth_headers).json()["id"] == 1
    cache.is_blacklisted.return_value = True
    assert client.get("/api/v1/auth/me", headers=auth_headers).status_code == 401


def test_refresh_rotates_tokens_and_logout_uses_current_token(client, user_service):
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "anna@example.com", "password": "valid123"},
    )
    old_tokens = login.json()
    response = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": old_tokens["refresh_token"]}
    )
    assert response.status_code == 200
    token = response.json()["access_token"]
    assert token != old_tokens["access_token"]

    response = client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 204
    user_service.logout.assert_awaited_once()
    assert user_service.logout.await_args.args[0]["sub"] == "1"


@pytest.mark.parametrize("quantity_field", ["quantity", "stock"])
def test_create_legacy_order(client, user_service, order_service, order, quantity_field):
    order_service.create_order.return_value = order
    response = client.post("/orders", json={"user_id": 1, "product_id": 2, quantity_field: 2})
    assert response.status_code == 201
    assert response.json() == {
        "id": 42, "user_id": 1, "product_id": 2, "quantity": 2, "message": "Заказ создан",
    }
    order_service.create_order.assert_awaited_once_with(user_id=1, product_id=2, quantity=2)


@pytest.mark.parametrize("error, expected", [(ValueError("Товар не найден"), 404),
                                            (InsufficientStockError("Нет остатка"), 409)])
def test_create_order_maps_service_errors(client, user_service, order_service, error, expected):
    order_service.create_order.side_effect = error
    response = client.post("/orders", json={"user_id": 1, "product_id": 2, "quantity": 2})
    assert response.status_code == expected
    assert response.json()["detail"] == str(error)


def test_create_order_rejects_invalid_quantity(client, user_service, order_service):
    response = client.post("/orders", json={"user_id": 1, "product_id": 2, "quantity": 0})
    assert response.status_code == 422
    order_service.create_order.assert_not_awaited()


def test_create_and_read_authenticated_order(client, auth_headers, order_service, order):
    order_service.create_order.return_value = order
    order_service.get_order.return_value = order
    response = client.post(
        "/api/v1/orders/", headers=auth_headers, json={"product_id": 2, "quantity": 2}
    )
    assert response.status_code == 201
    assert response.json()["items"] == [{"product_id": 2, "quantity": 2, "price": "150.00"}]
    assert client.get("/api/v1/orders/42", headers=auth_headers).json() == response.json()
    order_service.get_order.assert_awaited_once_with(42, user_id=1)


@pytest.mark.parametrize("action, expected_status", [("process", "processing"), ("cancel", "cancelled")])
def test_order_actions(client, auth_headers, order_service, order, action, expected_status):
    handler = getattr(order_service, f"{action}_order")
    order.status = expected_status
    handler.return_value = order
    response = client.post(f"/api/v1/orders/42/{action}", headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["status"] == expected_status
    handler.assert_awaited_once_with(42, user_id=1)


def test_pay_order_maps_insufficient_funds(client, auth_headers):
    service = Mock(spec=PaymentService)
    service.pay_order.side_effect = InsufficientFundsError("Недостаточно средств")
    main.app.dependency_overrides[get_payment_service] = lambda: service
    response = client.post("/api/v1/orders/42/pay", headers=auth_headers)
    assert response.status_code == 402
    service.pay_order.assert_awaited_once_with(42, user_id=1)



@pytest.fixture
def llm_client():
    client = Mock()
    client.chat.completions.create = AsyncMock()
    main.app.dependency_overrides[get_llm_client] = lambda: client
    return client


def test_support_returns_order_status_using_llm_response(client, auth_headers, llm_client, order):
    order_repo = Mock(spec=OrderRepository)
    order_repo.get_by_id.return_value = order
    main.app.dependency_overrides[get_order_repository] = lambda: order_repo

    create_completion = llm_client.chat.completions.create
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
        "/api/v1/support/", headers=auth_headers, json={"question": question}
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
    user_message = create_completion.await_args.kwargs["messages"][-1]
    assert user_message["role"] == "user"
    assert json.loads(user_message["content"]) == {"question": question}
    order_repo.get_by_id.assert_awaited_once_with(42)


def test_get_user_returns_429_after_ten_requests(client, user_service, monkeypatch):
    monkeypatch.setattr(main.limiter, "enabled", True)
    monkeypatch.setattr(main.limiter, "_limiter", FixedWindowRateLimiter(MemoryStorage()))
    monkeypatch.setattr(main.limiter, "_storage_dead", False)

    for _ in range(10):
        response = client.get("/api/v1/users/1")
        assert response.status_code == 200
        assert response.headers["X-RateLimit-Limit"] == "10"

    response = client.get("/api/v1/users/1")
    assert response.status_code == 429
    assert response.headers["X-RateLimit-Remaining"] == "0"
    assert user_service.user_repo.get_by_id.await_count == 10


@patch.object(ProductRepository, "get_list", return_value=[])
def test_empty_catalog_is_cached(get_list, client, cache):
    cache.get_products_page.return_value = None
    response = client.get("/api/v1/products/?skip=4&limit=2")
    assert response.status_code == 200
    assert response.json() == []
    get_list.assert_awaited_once_with(skip=4, limit=2)
    cache.set_products.assert_awaited_once_with([], limit=2, offset=4)


@patch.object(ProductRepository, "get_by_id", return_value=None)
@patch.object(OrderRepository, "create")
def test_missing_product_prevents_order_creation(create, get_by_id, client, user_service):
    response = client.post("/orders", json={"user_id": 1, "product_id": 404, "quantity": 1})
    assert response.status_code == 404
    get_by_id.assert_awaited_once_with(404, for_update=True)
    create.assert_not_awaited()


def test_support_keeps_authenticated_owner(client, auth_headers, llm_client, order):
    repo = Mock(spec=OrderRepository)
    repo.get_by_id.return_value = order
    main.app.dependency_overrides[get_order_repository] = lambda: repo
    create = llm_client.chat.completions.create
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
    path = "/api/v1/support/"
    payload = {"question": "Статус заказа 42?"}
    rejected = client.post(path, headers=auth_headers, json=payload)
    assert rejected.status_code == 200
    assert rejected.json()["handoff"] is True
    repo.get_by_id.assert_not_awaited()
    accepted = client.post(path, headers=auth_headers, json=payload)
    assert accepted.json()["answer"] == "Статус заказа: pending."
    repo.get_by_id.assert_awaited_once_with(42)
