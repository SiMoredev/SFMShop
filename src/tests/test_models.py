from decimal import Decimal

import pytest

from src.api.models.order import Order
from src.api.models.product import Product
from src.api.models.user import User
from src.core.exceptions import InsufficientStockError


@pytest.fixture
def user() -> User:
    return User("Анна", "anna@example.com")


def test_user_creation(user):
    assert user.name == "Анна"
    assert user.email == "anna@example.com"


def test_user_rename(user):
    user.name = "Мария"
    assert user.name == "Мария"


@pytest.mark.parametrize("name", [None, 42, str])
def test_user_rejects_non_string_name(name):
    with pytest.raises(TypeError, match="Имя должно быть строкой"):
        User(name, "anna@example.com")


def test_invalid_rename_preserves_name(user):
    with pytest.raises(TypeError, match="Имя должно быть строкой"):
        user.name = None
    assert user.name == "Анна"


@pytest.mark.parametrize("email", ["", "anna.example.com"])
def test_user_rejects_email_without_at_sign(email):
    with pytest.raises(ValueError, match="Неверный формат email"):
        User("Анна", email)


def test_user_str(user):
    assert str(user) == "Пользователь: Анна, email: anna@example.com"


def test_user_info(user):
    assert user.get_info() == "Пользователь: Анна, Email: anna@example.com"


def test_product_sale_updates_order_total(user):
    product = Product("Хлеб", Decimal("12.50"), 3)
    order = Order(user, product, order_id=7)
    assert order.calculate_total() == Decimal("37.50")
    product.sell(2)
    assert len(product) == 1
    assert order.calculate_total() == Decimal("12.50")
    assert order.to_dict()["products"][0]["quantity"] == 1
    assert "Хлеб" in str(order)


@pytest.mark.parametrize("stock", [-1, -3])
def test_product_rejects_negative_stock(stock):
    with pytest.raises(ValueError):
        Product("Хлеб", Decimal(10), stock)


@pytest.mark.parametrize("amount", [0, -1])
def test_invalid_sale_does_not_change_stock(amount):
    product = Product("Хлеб", Decimal(10), 2)
    with pytest.raises(ValueError):
        product.sell(amount)
    assert product.stock == 2


def test_product_cannot_sell_more_than_available():
    product = Product("Хлеб", Decimal(10), 2)
    with pytest.raises(InsufficientStockError):
        product.sell(3)
    assert product.stock == 2


def test_order_requires_same_owner(user):
    product = Product("Чай", Decimal(20), 1)
    first = Order(user, product)
    other = Order(User("Иван", "ivan@example.test"))
    with pytest.raises(ValueError, match="совпадать"):
        _ = first + other
