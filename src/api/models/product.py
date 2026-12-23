from abc import ABC, abstractmethod
from decimal import Decimal

from src.api.models.descriptors import PositiveNumber
from src.api.models.metaclasses import ModelRegistryMeta
from src.api.models.mixins import LoggableMixin, SerializableMixin
from src.core.exceptions import InsufficientStockError


class DiscountStrategy(ABC):
    @abstractmethod
    def apply(self, price: Decimal) -> Decimal:
        pass


class FixedDiscount(DiscountStrategy):
    def __init__(self, fixed_discount: Decimal) -> None:
        self.fixed_discount = fixed_discount

    def apply(self, price: Decimal) -> Decimal:
        return max(Decimal(0), price - self.fixed_discount)


class PersentDiscount(DiscountStrategy):
    def __init__(self, persent_discount) -> None:
        self.persent_discount = Decimal(str(persent_discount))

    def apply(self, price: Decimal) -> Decimal:
        return price * (1 - self.persent_discount / 100)


class Product(LoggableMixin, SerializableMixin, metaclass=ModelRegistryMeta):
    price = PositiveNumber[Decimal]("_price")
    stock = PositiveNumber[int]("_stock")

    def __init__(self, name: str, price: Decimal, stock: int):
        self.name = name
        self.price = price
        self.stock = stock
        self.id: int | None = None
        self.log(f"Создан товар: {name}, цена: {price}")

    @classmethod
    def from_dict(cls, data: dict) -> "Product":
        return cls(
            name=data["name"],
            price=Decimal(str(data["price"])),
            stock=data.get("stock", data.get("quantity", 0)),
        )

    def __str__(self):
        return (
            self.name
            + ", Цена: "
            + str(self.price)
            + " руб., Количество: "
            + str(self.stock)
        )

    def __repr__(self):
        return (
            "Product('"
            + self.name
            + "', "
            + str(self.price)
            + ", "
            + str(self.stock)
            + ")"
        )

    def __len__(self):
        return self.stock

    def __lt__(self, other):
        if not isinstance(other, Product):
            return NotImplemented
        return self.price < other.price

    def __eq__(self, other):
        if not isinstance(other, Product):
            return False
        return self.name == other.name and self.price == other.price

    def sell(self, amount):
        if type(amount) is not int or amount <= 0:
            raise ValueError("Количество должно быть положительным целым числом")
        if self.stock < amount:
            raise InsufficientStockError(
                f"Товара недостаточно. На складе: {self.stock}, требуется: {amount}"
            )
        self.stock -= amount

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "price": str(self.price),  # без подчёркивания, Decimal → str
            "quantity": self.stock,
            "total_price": str(self.get_total_price),
        }

    def calculate_price(self, discount: DiscountStrategy):
        if discount is None:
            return self.price
        return discount.apply(self.price)

    @property
    def get_total_price(self) -> Decimal:
        return self.price * self.stock


"""Тесты"""


def main():
    product_data = {"name": "pizza", "price": 2000, "quantity": 10}
    new_product = Product.from_dict(product_data)
    print(new_product)
    print(Product.calculate_price(new_product, PersentDiscount(10)))
    print(new_product.get_total_price)

    # Проверка регистрации
    print(ModelRegistryMeta._registry)
    # {"Product": <class 'Product'>, "Order": <class 'Order'>}

    # Использование to_dict()
    product = Product("Ноутбук", Decimal(1000), 10)
    print(product.to_dict())  # {"name": "Ноутбук", "price": 1000}


if __name__ == "__main__":
    main()
