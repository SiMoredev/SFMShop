import json
import logging
import time
from datetime import UTC, datetime

import pika
from pika.adapters.blocking_connection import BlockingChannel, BlockingConnection
from pika.exceptions import AMQPError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from src.core.config import settings
from src.database.models import Order, OutboxEvent, get_session

logger = logging.getLogger(__name__)
ORDER_QUEUE = "order_processing"
ORDER_TASKS = ("send_email", "update_stock", "generate_report")


def rabbitmq_parameters(host: str | None = None) -> pika.ConnectionParameters | pika.URLParameters:
    url = settings.rabbitmq_url
    broker_host = host or settings.rabbitmq_host
    params = (
        pika.URLParameters(url)
        if url and host is None
        else pika.ConnectionParameters(host=broker_host, port=settings.rabbitmq_port)
    )
    params.socket_timeout = settings.rabbitmq_socket_timeout
    params.stack_timeout = settings.rabbitmq_stack_timeout
    params.blocked_connection_timeout = settings.rabbitmq_blocked_timeout
    return params


class QueueProducer:
    QUEUE = ORDER_QUEUE

    def __init__(self, host: str | None = None):
        self.host = host
        self.connection: BlockingConnection | None = None
        self.channel: BlockingChannel | None = None

    def connect(self) -> bool:
        if self.channel is not None and self.channel.is_open:
            return True

        self.close()
        try:
            self.connection = BlockingConnection(rabbitmq_parameters(self.host))
            self.channel = self.connection.channel()
            self.channel.confirm_delivery()
            return True
        except (AMQPError, OSError):
            logger.exception("Ошибка подключения к RabbitMQ")
            self.close()
            return False

    def send(self, queue_name: str, message: dict) -> bool:
        try:
            body = json.dumps(message, ensure_ascii=False).encode()
        except (TypeError, ValueError):
            logger.exception("Не удалось сериализовать сообщение для %s", queue_name)
            return False

        if not self.connect():
            return False

        channel = self.channel
        if channel is None:
            return False

        try:
            channel.queue_declare(queue=queue_name, durable=True)
            channel.basic_publish(
                exchange="",
                routing_key=queue_name,
                body=body,
                mandatory=True,
                properties=pika.BasicProperties(
                    content_type="application/json", delivery_mode=2
                ),
            )
        except (AMQPError, OSError):
            logger.exception("Ошибка публикации в %s", queue_name)
            self.close()
            return False
        return True

    def send_order_task(self, order_id: int, task_type: str, data: dict) -> bool:
        return self.send(self.QUEUE, {**data, "task": task_type, "order_id": order_id})

    def send_order_tasks(self, order: Order, event_id: int) -> bool:
        data = {"user_id": order.user_id, "event_id": event_id}
        return all(self.send_order_task(order.id, task, data) for task in ORDER_TASKS)

    def close(self):
        connection, self.connection = self.connection, None
        self.channel = None
        if connection is not None and connection.is_open:
            try:
                connection.close()
            except (AMQPError, OSError):
                logger.warning("Не удалось закрыть соединение RabbitMQ", exc_info=True)


def send_message(queue_name: str, message: dict) -> bool:
    producer = QueueProducer()
    try:
        return producer.send(queue_name, message)
    finally:
        producer.close()


def publish_pending_orders():
    producer = QueueProducer()
    try:
        while True:
            published = False
            try:
                with get_session() as session, session.begin():
                    event = session.scalar(
                        select(OutboxEvent)
                        .where(
                            OutboxEvent.published_at.is_(None),
                            OutboxEvent.event_type == "order.created",
                        )
                        .order_by(OutboxEvent.id)
                        .limit(1)
                        .with_for_update(skip_locked=True)
                    )
                    if event is not None:
                        order = session.get(Order, event.payload["order_id"])
                        if order is None:
                            logger.warning("Заказ для события %s удалён", event.id)
                        if order is None or producer.send_order_tasks(order, event.id):
                            event.published_at = datetime.now(UTC)
                            published = True

                if not published:
                    if producer.connection is not None:
                        producer.connection.process_data_events(time_limit=1)
                    else:
                        time.sleep(1)
            except (SQLAlchemyError, AMQPError, OSError):
                logger.exception("Ошибка публикации из outbox")
                producer.close()
                time.sleep(1)
    finally:
        producer.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    try:
        publish_pending_orders()
    except KeyboardInterrupt:
        pass
