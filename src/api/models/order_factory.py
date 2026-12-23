
from src.api.models.order import Order, OrderCalculator, OrderValidator


class OrderFactory:
    """Фабрика для создания заказов"""
    @staticmethod
    def create_order(user, *products, order_id: int | None = None):
        order = Order(user, *products, order_id=order_id)
        OrderValidator.validate(order)
        OrderCalculator.calculate_total(order)
        return order
    
    @classmethod
    def create_order_from_dict(cls, data):
        """Создание заказа из словаря"""
        return cls.create_order(
            data["order_id"],
            data["items"],
            data["user"]
        )