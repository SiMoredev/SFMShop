import os

import pytest

from src.repositories.product_repository import ProductRepository


@pytest.mark.skipif(
    os.getenv("RUN_POSTGRES_TESTS") != "1", reason="Requires seeded PostgreSQL"
)
@pytest.mark.anyio
async def test_product_stock_after_migrations() -> None:
    from src.dependencies import async_session, engine

    try:
        async with async_session() as session:
            product = await ProductRepository(session).get_by_id(1)
            assert product is not None
            assert product.name == "Pizza"
            assert product.stock == 5
    finally:
        await engine.dispose()


@pytest.mark.skipif(
    os.getenv("RUN_POSTGRES_TESTS") != "1", reason="Requires seeded PostgreSQL"
)
@pytest.mark.anyio
async def test_order_loads_owner_and_products_after_migrations() -> None:
    from sqlalchemy.orm import selectinload

    from src.database.models import Order, OrderItems
    from src.dependencies import async_session, engine

    try:
        async with async_session() as session:
            order = await session.get(
                Order,
                2,
                options=[
                    selectinload(Order.user),
                    selectinload(Order.order_items).selectinload(OrderItems.product),
                ],
            )
            assert order is not None
            assert order.user.id == 2
            assert order.user.name == "Anna"
            assert len(order.order_items) == 1
            item = order.order_items[0]
            assert item.product.name == "Chocolate"
            assert order.total == item.price * item.quantity == 500
    finally:
        await engine.dispose()
