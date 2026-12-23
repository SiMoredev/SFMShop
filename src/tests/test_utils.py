from decimal import Decimal

import pytest

from src.api.models.delivery_strategy import ExpressDelivery, StandardDelivery
from src.api.models.order import Order, OrderCalculator
from src.api.models.product import Product
from src.api.models.user import User
from src.utils.calculations import calculate_total_orders, sort_orders_by_date


@pytest.fixture
def basket():
    return Order(User("Лена", "lena@example.test"), Product("Чай", Decimal("12.50"), 2))


@pytest.mark.parametrize("percent, expected", [(0, "25"), (12.5, "21.875"), (100, "0")])
def test_calculate_discount(basket, percent, expected):
    assert OrderCalculator.calculate_discount(basket, percent) == Decimal(expected)
    assert basket.calculate_total() == Decimal(25)


@pytest.mark.parametrize(
    "distance, regular, express", [(0, 0, 0), (1.5, 15, 30), (10, 100, 200)]
)
def test_calculate_delivery(distance, regular, express):
    assert StandardDelivery().calculate_cost(distance) == regular
    assert ExpressDelivery().calculate_cost(distance) == express


def test_empty_order_list():
    assert calculate_total_orders([]) == 0
    assert sort_orders_by_date([]) == []


def test_integer_percentage_keeps_decimal_price():
    from src.api.models.product import PersentDiscount

    assert PersentDiscount(10).apply(Decimal("12.50")) == Decimal("11.25")
