from decimal import Decimal
from unittest.mock import Mock

import pytest

from src.core.exceptions import (
    InsufficientFundsError,
    InsufficientStockError,
    InvalidOrderError,
)
from src.database.models import Order, OrderItems, Product, User
from src.repositories.order_repository import OrderRepository
from src.repositories.outbox_repository import OutboxRepository
from src.repositories.product_repository import ProductRepository
from src.repositories.user_repository import UserRepository
from src.services.order_service import OrderService
from src.services.payment_service import PaymentService


@pytest.fixture
def service():
    return OrderService(
        order_repo=Mock(spec=OrderRepository),
        product_repo=Mock(spec=ProductRepository),
        outbox_repo=Mock(spec=OutboxRepository),
    )


@pytest.fixture
def order():
    return Order(
        id=42, user_id=1, total=Decimal("300.00"), status="pending",
        order_items=[OrderItems(product_id=2, quantity=2, price=Decimal("150.00"))],
    )


@pytest.mark.anyio
async def test_create_order_reserves_stock_and_records_outbox(service):
    product = Product(id=2, price=Decimal("150.00"), stock=10)
    service.product_repo.get_by_id.return_value = product

    def assign_order_id(order):
        order.id = 42
        return order

    service.order_repo.create.side_effect = assign_order_id
    order = await service.create_order(user_id=1, product_id=2, quantity=2)

    service.product_repo.get_by_id.assert_awaited_once_with(2, for_update=True)
    assert order.total == Decimal("300.00")
    assert order.order_items[0].quantity == 2
    assert product.stock == 8
    service.outbox_repo.create.assert_awaited_once()
    event = service.outbox_repo.create.await_args.args[0]
    assert event.event_type == "order.created"
    assert event.payload == {"order_id": 42, "version": 1}


@pytest.mark.anyio
async def test_create_order_with_low_stock_does_not_save_order_or_event(service):
    product = Product(id=2, price=Decimal("150.00"), stock=1)
    service.product_repo.get_by_id.return_value = product

    with pytest.raises(InsufficientStockError):
        await service.create_order(user_id=1, product_id=2, quantity=2)

    assert product.stock == 1
    service.order_repo.create.assert_not_awaited()
    service.outbox_repo.create.assert_not_awaited()


@pytest.mark.anyio
async def test_process_order_then_cancel_returns_reserved_stock(service, order):
    service.order_repo.get_by_id.return_value = order
    processed = await service.process_order(order.id, user_id=1)
    assert processed.status == "processing"

    cancelled = await service.cancel_order(order.id, user_id=1)
    assert cancelled.status == "cancelled"
    service.product_repo.update_stock.assert_awaited_once_with(2, 2)

    with pytest.raises(ValueError):
        await service.cancel_order(order.id, user_id=1)
    service.product_repo.update_stock.assert_awaited_once_with(2, 2)


@pytest.mark.anyio
async def test_other_user_cannot_process_or_cancel_order(service, order):
    service.order_repo.get_by_id.return_value = order
    with pytest.raises(ValueError):
        await service.process_order(order.id, user_id=99)
    with pytest.raises(ValueError):
        await service.cancel_order(order.id, user_id=99)
    assert order.status == "pending"
    service.product_repo.update_stock.assert_not_awaited()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "status, balance, error",
    [
        ("processing", Decimal(500), None),
        ("processing", Decimal(200), InsufficientFundsError),
        ("pending", Decimal(500), InvalidOrderError),
    ],
)
async def test_pay_order(order, status, balance, error):
    order.status = status
    user = User(id=1, balance=balance)
    orders = Mock(spec=OrderRepository)
    users = Mock(spec=UserRepository)
    orders.get_by_id.return_value = order
    users.get_by_id.return_value = user
    payment = PaymentService(order_repo=orders, user_repo=users)

    if error is None:
        await payment.pay_order(order.id, user_id=1)
        assert order.status == "paid"
        assert user.balance == Decimal(200)
    else:
        with pytest.raises(error):
            await payment.pay_order(order.id, user_id=1)
        assert order.status == status
        assert user.balance == balance
