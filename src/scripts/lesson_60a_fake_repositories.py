# Файл scripts/lesson_60a_fake_repositories.py
import asyncio
import sys
from decimal import Decimal
from pathlib import Path
from typing import cast
from unittest.mock import AsyncMock, create_autospec

# Корень проекта в sys.path, чтобы импорт src.* работал при запуске файла напрямую
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


class SimpleProduct:
    """Простая модель товара для тестирования."""

    def __init__(self, id, price, stock):
        self.id = id
        self.price = price
        self.stock = stock


class FakeProductRepository:
    """Заглушка: возвращает заранее заданный товар."""

    def __init__(self, product):
        self.product = product

    async def get_by_id(self, product_id, for_update=False):
        return self.product


class FakeOrderRepository:
    """Заглушка: сохраняет заказы в список."""

    def __init__(self):
        self.saved_orders = []

    async def create(self, order):
        order.id = len(self.saved_orders) + 1
        self.saved_orders.append(order)
        return order


def make_service(product):
    from src.repositories.order_repository import OrderRepository
    from src.repositories.outbox_repository import OutboxRepository
    from src.repositories.product_repository import ProductRepository
    from src.services.order_service import OrderService

    orders = create_autospec(OrderRepository, instance=True)
    products = create_autospec(ProductRepository, instance=True)
    outbox = create_autospec(OutboxRepository, instance=True)
    cast(AsyncMock, orders.create).side_effect = FakeOrderRepository().create
    cast(AsyncMock, products.get_by_id).side_effect = FakeProductRepository(product).get_by_id
    return OrderService(order_repo=orders, product_repo=products, outbox_repo=outbox)


async def test_order_with_discount():
    """Проверяем скидку 10% при заказе от 10 штук."""
    product = SimpleProduct(id=1, price=Decimal(1000), stock=50)
    service = make_service(product)

    order = await service.create_order(user_id=1, product_id=1, quantity=10)

    assert order.total == Decimal(9000)
    assert product.stock == 40
    cast(AsyncMock, service.outbox_repo.create).assert_awaited_once()


async def test_insufficient_stock():
    """При нехватке товара не создаём заказ и событие."""
    from src.core.exceptions import InsufficientStockError

    product = SimpleProduct(id=1, price=Decimal(1000), stock=3)
    service = make_service(product)

    try:
        await service.create_order(user_id=1, product_id=1, quantity=10)
    except InsufficientStockError:
        assert product.stock == 3
        cast(AsyncMock, service.order_repo.create).assert_not_awaited()
        cast(AsyncMock, service.outbox_repo.create).assert_not_awaited()
    else:
        raise AssertionError("Ожидалась ошибка InsufficientStockError")


if __name__ == "__main__":
    asyncio.run(test_order_with_discount())
    asyncio.run(test_insufficient_stock())
    print("Обе проверки пройдены.")
