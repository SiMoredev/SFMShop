from decimal import Decimal
from typing import cast
from unittest.mock import MagicMock, Mock

import psycopg2
import pytest
from pydantic import EmailStr, TypeAdapter
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.database import connection as db
from src.database import queries
from src.database import queries_orm as orm
from src.database.models import Base, User


@pytest.fixture
def sql_cursor():
    conn = MagicMock()
    cursor = cast(Mock, conn.cursor).return_value
    cursor.__enter__.return_value = cursor
    conn.__enter__.return_value = conn
    return conn, cursor


def test_connections_commit_rollback_and_close(monkeypatch, sql_cursor, capsys):
    conn, cursor = sql_cursor
    connect = MagicMock(return_value=conn)
    monkeypatch.setattr(db.psycopg2, "connect", connect)
    assert db.connect_to_db(50) is conn
    assert cast(Mock, cursor.execute).call_count == 5
    with db.get_connection(read_only=True) as actual:
        assert actual is conn
        connect.assert_called_with(**db.REPLICA_DB)
    with pytest.raises(RuntimeError), db.get_connection():
        raise RuntimeError("abort")
    cast(Mock, conn.rollback).assert_called_once()
    cast(Mock, cursor.fetchone).return_value = ("PostgreSQL test",)
    db.test_connection()
    assert "PostgreSQL test" in capsys.readouterr().out
    assert cast(Mock, conn.commit).call_count == 2
    assert cast(Mock, conn.close).call_count == 3


def test_raw_user_and_product_writes(sql_cursor):
    conn, cursor = sql_cursor
    with pytest.raises(db.ValidationEmailError):
        db.create_user(conn, "Anna", "invalid")
    created = db.create_user(conn, "Anna", "anna@example.com")
    assert created is not None and "Anna" in created
    cast(Mock, cursor.fetchone).return_value = (7,)
    assert db.add_product(conn, "Bread", Decimal(10), 2) == {"id": 7}
    assert db.create_order(conn, 1, Decimal(10)) == cursor.rowcount
    assert "7" in db.update_product_db(conn, 7, "Bread", Decimal(11), 2)
    assert db.delete_product_db(conn, 7) == cursor.rowcount
    cast(Mock, cursor.execute).side_effect = psycopg2.errors.UniqueViolation
    assert db.create_user(conn, "Anna", "anna@example.com") is None
    assert db.add_product(conn, "Bread", Decimal(10), 2) is None
    assert cast(Mock, conn.rollback).call_count == 2


@pytest.mark.parametrize("function, args, accessor", [
    (db.get_users, (2, 1), "fetchall"),
    (db.get_user_by_id, (1,), "fetchone"),
    (db.get_all_orders, (1,), "fetchall"),
    (db.get_product_by_id, (2,), "fetchone"),
    (db.get_all_products, (), "fetchall"),
    (db.get_products_page, (2, 1), "fetchall"),
    (queries.get_order_statistics, (), "fetchall"),
    (queries.get_orders_with_products, (1,), "fetchall"),
    (queries.get_user_orders_history, (1,), "fetchall"),
    (queries.get_top_products, (2,), "fetchall"),
])
def test_query_returns_cursor_rows(sql_cursor, function, args, accessor):
    conn, cursor = sql_cursor
    rows = (("row", 1),)
    cast(Mock, getattr(cursor, accessor)).return_value = rows
    assert function(conn, *args) == rows
    execute = cast(Mock, cursor.execute)
    execute.assert_called_once()
    if args:
        assert execute.call_args_list[-1].args[1] == args


def test_order_transaction_and_insufficient_balance(sql_cursor):
    conn, cursor = sql_cursor
    cast(Mock, cursor.fetchone).side_effect = [{"balance": 100}, {"id": 9}, {"balance": 1}]
    assert queries.create_order(conn, 1, 2, 1, 10) == 9
    cast(Mock, conn.commit).assert_called_once()
    assert cast(Mock, cursor.execute).call_args_list[-1].args[1] == (1, 2)
    with pytest.raises(ValueError, match="Недостаточно"):
        queries.create_order(conn, 1, 2, 1, 10)
    assert conn.rollback.called


def test_financial_queries_and_rollback(monkeypatch, sql_cursor):
    conn, cursor = sql_cursor
    monkeypatch.setattr(queries, "connect_to_db", lambda: conn)
    cast(Mock, cursor.fetchone).side_effect = [(100,), (30,), (2,), (100,), None]
    cursor.rowcount = 1
    assert queries.read_user_balance(1) == 100
    assert queries.calculate_total_revenue("2024-01-01", "2024-01-02") == {
        "total": 30, "count": 2, "average": 15,
    }
    assert queries.critical_financial_operation(10, 1, 2)
    with pytest.raises(ValueError, match="не найден"):
        queries.critical_financial_operation(10, 1, 2)
    cast(Mock, cursor.execute).side_effect = psycopg2.OperationalError
    with pytest.raises(psycopg2.OperationalError):
        queries.calculate_total_revenue("2024-01-01", "2024-01-02")
    assert cast(Mock, conn.rollback).call_count == 2


def test_index_is_removed_even_when_operation_fails(sql_cursor, monkeypatch):
    conn, cursor = sql_cursor
    monkeypatch.setattr(queries, "connect_to_db", lambda: conn)
    with pytest.raises(ValueError), queries.price_index(conn):
        raise ValueError("abort")
    assert "DROP INDEX" in cast(Mock, cursor.execute).call_args_list[-1].args[0]
    queries.create_indexes(conn)
    fetchall = cast(Mock, cursor.fetchall)
    fetchall.side_effect = [[{"QUERY PLAN": "test"}], [{"id": 3}]] * 2
    assert queries.get_user_orders(1) == [{"id": 3}]
    assert queries.get_user_orders_optimized(conn, 1) == [{"id": 3}]
    fetchall.side_effect = None
    fetchall.return_value = [("Bread", 10)]
    assert queries.find_products_by_price(cursor, 10) == [("Bread", 10)]
    assert queries.measure(lambda: None, repeats=2) >= 0
    queries.measure_index_performance(10, repeats=1)


@pytest.fixture
def orm_session(monkeypatch):
    engine = create_engine("sqlite://")
    tables = [Base.metadata.tables[name] for name in ("users", "products", "orders", "order_items")]
    Base.metadata.create_all(engine, tables=tables)
    session = sessionmaker(engine)
    with session.begin() as s:
        s.add(User(id=1, name="Anna", email="anna@example.com", balance=100, hashed_password="test"))
    monkeypatch.setattr(orm, "get_session", session)
    yield session
    engine.dispose()


def test_orm_product_crud(orm_session):
    product = orm.add_product("Bread", Decimal(15), 5)
    id_ = product["id"]
    stored = orm.get_product_by_id(id_)
    assert stored is not None and stored["stock"] == 5
    orm.update_product(id_, "Toast", Decimal(17), 4)
    assert orm.get_products_page() == [{"id": id_, "name": "Toast", "price": 17, "stock": 4}]
    assert orm.delete_product(id_) is True
    assert orm.delete_product(id_) is False
    assert orm.get_product_by_id(id_) is None


def test_orm_order_lifecycle_and_reads(orm_session):
    id_ = orm.add_product("Bread", Decimal(15), 5)["id"]
    order_id = orm.create_order(1, id_, 2)
    order = orm.get_order(order_id)
    product = orm.get_product_by_id(id_)
    user = orm.get_user_by_id(1)
    assert order is not None and order.total == 30
    assert product is not None and product["stock"] == 3
    assert user is not None and user["name"] == "Anna"
    assert orm.get_user_by_id(9) is None
    users = orm.get_users(1, 0)
    assert users is not None and users[0]["id"] == 1
    assert orm.get_user_orders(1)[0]["id"] == order_id
    assert orm.get_user_orders(9) == []
    assert orm.get_all_orders_with_users()[0]["user_name"] == "Anna"
    assert orm.get_orders_with_products(1)[0]["quantity"] == 2
    assert "обработан" in orm.process_order(order_id)
    assert "processing" in orm.process_order(order_id)
    assert orm.delete_order(order_id)
    assert not orm.delete_order(order_id)
    assert "не найден" in orm.process_order(order_id)


@pytest.mark.parametrize("user_id, product_id, quantity, message", [
    (9, 1, 1, "Пользователь не найден"), (1, 9, 1, "Товары не найдены"),
    (1, 1, 0, "Количество"), (1, 1, 9, "недостаточно на складе"),
    (1, 1, 5, "Недостаточно средств"),
])
def test_orm_order_rejects_invalid_input(orm_session, user_id, product_id, quantity, message):
    orm.add_product("Bread", Decimal(30), 5)
    with pytest.raises(ValueError, match=message):
        orm.create_order(user_id, product_id, quantity)
    stored = orm.get_product_by_id(1)
    assert stored is not None and stored["stock"] == 5


def test_orm_write_failures_rollback(monkeypatch):
    session = MagicMock()
    cast(Mock, session.commit).side_effect = RuntimeError("write failed")
    monkeypatch.setattr(orm, "get_session", lambda: session)
    email = TypeAdapter(EmailStr).validate_python("anna@example.com")
    with pytest.raises(RuntimeError, match="write failed"):
        orm.create_user("Anna", email)
    with pytest.raises(RuntimeError, match="write failed"):
        orm.add_product("Bread", Decimal(10))
    with pytest.raises(RuntimeError, match="write failed"):
        orm.update_product(1, "Bread", Decimal(10), 2)
    assert cast(Mock, session.rollback).call_count == cast(Mock, session.close).call_count == 3
