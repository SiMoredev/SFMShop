from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.database.models import Product
from src.schemas.product import ProductUpdate


class ProductRepository:
    """Репозиторий для работы с товарами."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_id(self, product_id: int, for_update: bool = False) -> Product | None:
        query = select(Product).where(Product.id == product_id)
        if for_update:
            query = query.with_for_update()
        return await self.session.scalar(query)

    async def get_list(
        self,
        skip: int = 0,
        limit: int = 100,
        ) -> list[Product]:
        """Получить список товаров с пагинацией."""
        result = await self.session.execute(
            select(Product).offset(skip).limit(limit)
            )
        return list(result.scalars().all())

    async def create(self, product: Product) -> Product:
        self.session.add(product)
        await self.session.flush()
        return product

    async def delete(self, product_id: int) -> bool:
        deleted_id = await self.session.scalar(
            delete(Product).where(Product.id == product_id).returning(Product.id)
        )
        return deleted_id is not None

    async def update(self, product_id: int, new_product_data: ProductUpdate) -> Product | None:
        product = await self.get_by_id(product_id, for_update=True)
        if product is None:
            raise ValueError(f"Товар {product_id} не найден")
        product.name = new_product_data.name
        product.price = new_product_data.price
        product.stock = new_product_data.stock
        return product

    async def update_stock(
        self,
        product_id: int,
        quantity_delta: int,
        ) -> None:
        """Обновить остаток товара."""
        product = await self.get_by_id(product_id, for_update=True)
        if product is None:
            raise ValueError(f"Товар {product_id} не найден")
        product.stock += quantity_delta

    async def search(
        self,
        name_query: str | None = None,
        min_price: float | None = None,
        max_price: float | None = None,
        ) -> list[Product]:
        """Поиск товаров по подстроке названия и диапазону цены."""
        query = select(Product)
        if name_query:
            query = query.where(Product.name.ilike(f"%{name_query}%"))
        if min_price is not None:
            query = query.where(Product.price >= min_price)
        if max_price is not None:
            query = query.where(Product.price <= max_price)
        result = await self.session.execute(query)
        return list(result.scalars().all())