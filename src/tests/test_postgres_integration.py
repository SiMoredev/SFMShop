import os

import pytest

from src.repositories.product_repository import ProductRepository


@pytest.mark.skipif(os.getenv("RUN_POSTGRES_TESTS") != "1", reason="Requires seeded PostgreSQL")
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
