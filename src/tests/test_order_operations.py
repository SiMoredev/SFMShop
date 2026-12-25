from decimal import Decimal
from typing import cast
from unittest.mock import AsyncMock, call, create_autospec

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
        order_repo=create_autospec(OrderRepository, instance=True),
        product_repo=create_autospec(ProductRepository, instance=True),
        outbox_repo=create_autospec(OutboxRepository, instance=True),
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
    get_product = cast(AsyncMock, service.product_repo.get_by_id)
    get_product.return_value = product

    def assign_order_id(order):
        order.id = 42
        return order

    cast(AsyncMock, service.order_repo.create).side_effect = assign_order_id
    order = await service.create_order(user_id=1, product_id=2, quantity=2)

    get_product.assert_awaited_once_with(2, for_update=True)
    assert order.total == Decimal("300.00")
    assert order.order_items[0].quantity == 2
    assert product.stock == 8
    create_event = cast(AsyncMock, service.outbox_repo.create)
    create_event.assert_awaited_once()
    event = create_event.await_args_list[-1].args[0]
    assert event.event_type == "order.created"
    assert event.payload == {"order_id": 42, "version": 1}


@pytest.mark.anyio
async def test_create_order_with_low_stock_does_not_save_order_or_event(service):
    product = Product(id=2, price=Decimal("150.00"), stock=1)
    cast(AsyncMock, service.product_repo.get_by_id).return_value = product

    with pytest.raises(InsufficientStockError):
        await service.create_order(user_id=1, product_id=2, quantity=2)

    assert product.stock == 1
    cast(AsyncMock, service.order_repo.create).assert_not_awaited()
    cast(AsyncMock, service.outbox_repo.create).assert_not_awaited()


@pytest.mark.anyio
async def test_process_order_then_cancel_returns_reserved_stock(service, order):
    cast(AsyncMock, service.order_repo.get_by_id).return_value = order
    processed = await service.process_order(order.id, user_id=1)
    assert processed.status == "processing"

    cancelled = await service.cancel_order(order.id, user_id=1)
    assert cancelled.status == "cancelled"
    update_stock = cast(AsyncMock, service.product_repo.update_stock)
    update_stock.assert_awaited_once_with(2, 2)

    with pytest.raises(ValueError):
        await service.cancel_order(order.id, user_id=1)
    update_stock.assert_awaited_once_with(2, 2)


@pytest.mark.anyio
async def test_other_user_cannot_process_or_cancel_order(service, order):
    cast(AsyncMock, service.order_repo.get_by_id).return_value = order
    with pytest.raises(ValueError):
        await service.process_order(order.id, user_id=99)
    with pytest.raises(ValueError):
        await service.cancel_order(order.id, user_id=99)
    assert order.status == "pending"
    cast(AsyncMock, service.product_repo.update_stock).assert_not_awaited()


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
    orders = create_autospec(OrderRepository, instance=True)
    users = create_autospec(UserRepository, instance=True)
    cast(AsyncMock, orders.get_by_id).return_value = order
    cast(AsyncMock, users.get_by_id).return_value = user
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


@pytest.mark.anyio
async def test_pay_order_twice_charges_once(order):
    order.status = "processing"
    user = User(id=1, balance=Decimal("700.00"))
    orders = create_autospec(OrderRepository, instance=True)
    users = create_autospec(UserRepository, instance=True)
    cast(AsyncMock, orders.get_by_id).return_value = order
    cast(AsyncMock, users.get_by_id).return_value = user
    payment = PaymentService(order_repo=orders, user_repo=users)
    await payment.pay_order(order.id, user_id=1)
    assert order.status == "paid"
    assert user.balance == Decimal(400)
    with pytest.raises(InvalidOrderError, match="Нельзя перевести заказ из 'paid' в 'paid'"):
        await payment.pay_order(order.id, user_id=1)
    assert order.status == "paid"
    assert user.balance == Decimal(400)


@pytest.mark.anyio
async def test_pay_order_rejects_foreign_order(order):
    order.status = "processing"
    orders = create_autospec(OrderRepository, instance=True)
    users = create_autospec(UserRepository, instance=True)
    payment = PaymentService(order_repo=orders, user_repo=users)
    cast(AsyncMock, orders.get_by_id).return_value = order
    with pytest.raises(ValueError, match="Заказ 42 не найден"):
        await payment.pay_order(order.id, user_id=99)
    cast(AsyncMock, users.get_by_id).assert_not_awaited()
    cast(AsyncMock, orders.get_by_id).assert_awaited_once_with(
        order.id, for_update=True
    )
    assert order.status == "processing"


@pytest.mark.anyio
async def test_cancel_paid_order_keeps_stock(order, service):
    order.status = "paid"
    cast(AsyncMock, service.order_repo.get_by_id).return_value = order
    with pytest.raises(InvalidOrderError):
        await service.cancel_order(order.id, order.user_id)
    assert order.status == "paid"
    cast(AsyncMock, service.product_repo.update_stock).assert_not_awaited()


@pytest.mark.anyio
async def test_cancel_order_restores_each_item(order, service):
    product = OrderItems(product_id=7, quantity=3, price=Decimal("500.00"))
    order.order_items.append(product)
    cast(AsyncMock, service.order_repo.get_by_id).return_value = order
    await service.cancel_order(order.id, order.user_id)
    assert order.status == "cancelled"
    update_stock = cast(AsyncMock, service.product_repo.update_stock)

    update_stock.assert_has_awaits([
        call(2, 2),
        call(7, 3),
    ], any_order=True)
    assert update_stock.await_count == 2


@pytest.mark.anyio
async def test_process_empty_order_keeps_status(order, service):
    order.order_items.clear()
    get_by_id = cast(AsyncMock, service.order_repo.get_by_id)
    get_by_id.return_value = order
    with pytest.raises(InvalidOrderError, match="нет позиций"):
        await service.process_order(order.id, order.user_id)
    get_by_id.assert_awaited_once_with(
    order.id, for_update=True
    )
    assert order.status == "pending"


@pytest.mark.anyio
@pytest.mark.parametrize(
    "user_id, order_exists, has_access",
    [
        (1, True, True),
        (99, True, False),
        (1, False, False),
    ],
)
async def test_get_order_access(service, order, user_id, order_exists, has_access):
    get_by_id = cast(AsyncMock, service.order_repo.get_by_id)
    get_by_id.return_value = order if order_exists else None

    result = await service.get_order(order.id, user_id)
    expected = order if has_access else None
    assert result is expected

    get_by_id.assert_awaited_once_with(order.id)