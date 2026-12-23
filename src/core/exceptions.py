class SFMShopException(Exception):
    """Базовое исключение для проекта SFMShop"""

class InsufficientStockError(SFMShopException):
    """Товара недостаточно на складе"""

class InvalidOrderError(SFMShopException):
    """Заказ невалиден"""

class NegativePriceError(SFMShopException):
    """Цена не может быть отрицательной"""

class ValidationEmailError(SFMShopException):
    """Некорректно указан email"""

class ZeroQuantityError(SFMShopException):
    """Количество товаров не может равняться нулю"""

class NotUniqueEmailError(SFMShopException):
    """Неуникальный email"""

class OrderError(SFMShopException):
    """Ошибка при создании заказа"""

class InsufficientFundsError(SFMShopException):
    """Недостаточно средств на балансе"""
