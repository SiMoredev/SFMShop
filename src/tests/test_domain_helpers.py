from decimal import Decimal
from typing import cast
from unittest.mock import Mock, create_autospec

import pytest

from src.api.models.delivery_strategy import ExpressDelivery, StandardDelivery
from src.api.models.order import Order, OrderCalculator, OrderValidator
from src.api.models.order_factory import OrderFactory
from src.api.models.payments import CardPayment
from src.api.models.product import (
    DiscountStrategy,
    FixedDiscount,
    PersentDiscount,
    Product,
)
from src.api.models.user import User
from src.utils import calculations


def test_catalog_totals_and_grouping():
    products = calculations.create_test_products(5)
    catalog = calculations.create_products_catalog(products)
    assert calculations.find_product_fast(catalog, 3) is products[3]
    assert calculations.find_product_fast(catalog, 9) is None
    orders = calculations.create_test_orders(3)
    orders[2].user_id = 1
    assert calculations.calculate_total_orders(orders) == 3300
    assert dict(calculations.group_orders_by_user(orders)) == {0: orders[:2], 1: orders[2:]}


def test_benchmarks_report_all_three_comparisons(monkeypatch, capsys):
    orders = calculations.create_test_orders(5)
    products = calculations.create_test_products(501)
    monkeypatch.setattr(calculations, "create_test_orders", lambda count: list(reversed(orders)))
    monkeypatch.setattr(calculations, "create_test_products", lambda count: products)
    results = calculations.benchmark_optimizations()
    assert set(results) == {"sum", "sorting", "search"}
    assert all(result["speedup"] >= 0 for result in results.values())
    assert "ИТОГОВЫЕ РЕЗУЛЬТАТЫ" in capsys.readouterr().out


def test_products_prices_discounts_and_comparison():
    bread = Product.from_dict({"name": "Bread", "price": "30", "stock": 2})
    toast = Product("Toast", Decimal(35), 1)
    assert bread == Product("Bread", Decimal(30), 1)
    assert sorted([toast, bread]) == [bread, toast]
    assert bread.get_total_price == bread.get_total_price == Decimal(60)
    # Реализация поддерживает None для цены без скидки.
    assert bread.calculate_price(cast(DiscountStrategy, None)) == Decimal(30)
    assert bread.calculate_price(FixedDiscount(Decimal(40))) == 0
    assert bread.calculate_price(PersentDiscount(Decimal(20))) == 24
    with pytest.raises(ValueError):
        bread.price = Decimal(-1)


def test_order_basket_and_factory():
    user = create_autospec(User, instance=True, name="customer")
    user.name = "Anna"
    bread = Product("Bread", Decimal(30), 2)
    toast = Product("Toast", Decimal(35), 1)
    order = OrderFactory.create_order(user, bread, order_id=7)
    assert OrderValidator.validate(order)
    assert bread in order and "Bread" in order
    with pytest.raises(KeyError):
        order.add_product(bread)
    order.add_product(toast)
    assert len(order) == 2 and order.calculate_total() == 95
    assert OrderCalculator.calculate_discount(order, 10) == Decimal("85.50")
    assert len(order + Order(user, toast)) == 3
    assert min(Order(user, order_id=9), order) is order
    with pytest.raises(ValueError, match="совпадать"):
        _ = order + Order(create_autospec(User, instance=True), toast)


@pytest.mark.parametrize("user, products, error", [
    (None, (), ValueError), (None, (object(),), ValueError),
    ("Anna", (object(),), TypeError),
])
def test_order_validation_rejects_bad_inputs(user, products, error):
    with pytest.raises(error):
        OrderValidator.validate(Order(user, *products))


def test_delivery_and_card_payment():
    assert StandardDelivery().calculate_cost(5) == 50
    assert ExpressDelivery().calculate_cost(5) == 100
    payment = CardPayment(70)
    payment.log = Mock()
    payment.process()
    assert payment.amount == 70
    payment.log.assert_called_once()
