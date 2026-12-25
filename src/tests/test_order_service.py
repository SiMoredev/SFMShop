from decimal import Decimal
from unittest.mock import create_autospec

import pytest

from src.repositories.order_repository import OrderRepository
from src.repositories.outbox_repository import OutboxRepository
from src.repositories.product_repository import ProductRepository
from src.services.order_service import OrderService


@pytest.fixture
def order_service() -> OrderService:
    return OrderService(
        order_repo=create_autospec(OrderRepository, instance=True),
        product_repo=create_autospec(ProductRepository, instance=True),
        outbox_repo=create_autospec(OutboxRepository, instance=True),
    )


@pytest.mark.parametrize(
    "price, quantity, expected",
    [
        pytest.param("1000", 0, "0.00", id="zero-quantity"),
        pytest.param("1000", 1, "1000.00", id="one-item"),
        pytest.param("1000", 9, "9000.00", id="below-threshold"),
        pytest.param("1000", 10, "9000.00", id="at-threshold"),
        pytest.param("1000", 11, "9900.00", id="above-threshold"),
        pytest.param("1000", 12, "10800.00", id="bulk-order"),
        pytest.param("0", 10, "0.00", id="zero-price"),
        pytest.param("0.01", 10, "0.09", id="one-kopeck"),
        # После скидки получаем 0.594, 1.485 и 0.396 соответственно.
        pytest.param("0.06", 11, "0.59", id="round-down"),
        pytest.param("0.15", 11, "1.49", id="round-half-up"),
        pytest.param("0.04", 11, "0.40", id="round-up"),
    ],
)
def test_calculate_total(
    order_service: OrderService, price: str, quantity: int, expected: str
) -> None:
    total = order_service._calculate_total(price=Decimal(price), quantity=quantity)

    assert total == Decimal(expected)
    assert total.as_tuple().exponent == -2