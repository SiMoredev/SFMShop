import json
from typing import cast
from unittest.mock import MagicMock, Mock

import pika
import pytest
from pika.exceptions import AMQPConnectionError, AMQPError
from pika.spec import Basic

from src.database.models import Order, OrderTaskResult
from src.services import queue_consumer, queue_producer


def test_producer_publishes_three_tasks_over_one_connection(monkeypatch):
    connection = Mock()
    connect = Mock(return_value=connection)
    monkeypatch.setattr(queue_producer, "BlockingConnection", connect)
    producer = queue_producer.QueueProducer()

    assert producer.send_order_tasks(Order(id=42, user_id=1), event_id=17)

    connect.assert_called_once()
    channel = cast(Mock, connection.channel).return_value
    cast(Mock, channel.confirm_delivery).assert_called_once()
    publications = [call.kwargs for call in cast(Mock, channel.basic_publish).call_args_list]
    assert [json.loads(p["body"]) for p in publications] == [
        {"task": name, "order_id": 42, "user_id": 1, "event_id": 17}
        for name in ("send_email", "update_stock", "generate_report")
    ]
    assert all(p["routing_key"] == "order_processing" and p["mandatory"] for p in publications)


def test_producer_reports_broker_unavailable(monkeypatch):
    monkeypatch.setattr(
        queue_producer, "BlockingConnection", Mock(side_effect=AMQPConnectionError)
    )
    producer = queue_producer.QueueProducer()
    assert producer.send_order_task(42, "generate_report", {}) is False
    assert producer.channel is None


@pytest.fixture
def consumer(monkeypatch):
    monkeypatch.setattr(queue_consumer, "save_log", Mock())
    return queue_consumer.QueueConsumer()


def test_consumer_acknowledges_saved_task(consumer, monkeypatch):
    handler = Mock(return_value=True)
    monkeypatch.setattr(consumer, "_handle_task", handler)
    channel = Mock()

    consumer.process_message(
        channel, Basic.Deliver(delivery_tag=1), pika.BasicProperties(),
        b'{"task":"generate_report","order_id":42}',
    )

    handler.assert_called_once_with("generate_report", 42)
    cast(Mock, channel.basic_ack).assert_called_once_with(delivery_tag=1)
    cast(Mock, channel.basic_publish).assert_not_called()


def test_consumer_sends_third_failed_attempt_to_error_queue(consumer, monkeypatch):
    handler = Mock(side_effect=RuntimeError("SMTP недоступен"))
    monkeypatch.setattr(consumer, "_handle_task", handler)
    body = b'{"task":"send_email","order_id":42}'
    properties = pika.BasicProperties()

    for attempt in range(1, 4):
        channel = Mock()
        consumer.process_message(channel, Basic.Deliver(delivery_tag=attempt), properties, body)
        assert [call[0] for call in channel.mock_calls] == ["basic_publish", "basic_ack"]
        publication = cast(Mock, channel.basic_publish).call_args_list[-1].kwargs
        assert publication["body"] == body
        assert publication["routing_key"] == (
            "order_processing" if attempt < 3 else "order_processing_errors"
        )
        properties = publication["properties"]
        assert properties.headers["x-retry-count"] == attempt
    assert handler.call_count == 3


def test_consumer_leaves_message_unacknowledged_if_retry_publication_fails(consumer):
    channel = Mock()
    basic_publish = cast(Mock, channel.basic_publish)
    basic_publish.side_effect = AMQPError("Ошибка подтверждения брокера")

    with pytest.raises(AMQPError):
        consumer.process_message(
            channel, Basic.Deliver(delivery_tag=1), pika.BasicProperties(), b"invalid json"
        )

    basic_publish.assert_called_once()
    cast(Mock, channel.basic_ack).assert_not_called()


def test_consumer_skips_email_when_result_already_exists(consumer, monkeypatch):
    session = MagicMock()
    session.__enter__.return_value = session
    cast(Mock, session.scalar).return_value = Order(id=42, user_id=1)
    cast(Mock, session.get).return_value = OrderTaskResult(order_id=42, task="send_email", result={})
    send_email = Mock()
    save_log = Mock()
    monkeypatch.setattr(queue_consumer, "save_log", save_log)
    monkeypatch.setattr(queue_consumer, "get_session", lambda: session)
    monkeypatch.setattr(queue_consumer, "send_email", send_email)
    channel = Mock()

    consumer.process_message(
        channel, Basic.Deliver(delivery_tag=1), pika.BasicProperties(),
        b'{"task":"send_email","order_id":42}',
    )

    send_email.assert_not_called()
    cast(Mock, session.add).assert_not_called()
    cast(Mock, channel.basic_ack).assert_called_once_with(delivery_tag=1)
    assert save_log.call_args_list[-1].args[0]["event"] == "duplicate"
