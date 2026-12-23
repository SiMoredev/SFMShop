import json
import logging
import smtplib
import ssl
import time
from email.message import EmailMessage

import pika
from pika.adapters.blocking_connection import BlockingChannel, BlockingConnection
from pika.exceptions import AMQPError
from pika.spec import Basic, BasicProperties
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from src.core.config import settings
from src.database.models import Order, OrderTaskResult, get_session
from src.services.log_service import save_log
from src.services.queue_producer import ORDER_QUEUE, ORDER_TASKS, rabbitmq_parameters


def send_email(order: Order) -> dict:
    smtp_host = settings.smtp_host
    sender = settings.smtp_from
    message = EmailMessage()
    message["From"] = sender
    message["To"] = order.user.email
    message["Subject"] = f"SFMShop — заказ №{order.id}"
    message["Message-ID"] = f"<sfmshop.order.{order.id}@{sender.rsplit('@', 1)[-1]}>"
    message.set_content(f"Заказ №{order.id} принят. Сумма: {order.total}.")
    with smtplib.SMTP(smtp_host, settings.smtp_port, timeout=settings.smtp_timeout) as smtp:
        if settings.smtp_starttls:
            smtp.starttls(context=ssl.create_default_context())
        if settings.smtp_user:
            if not settings.smtp_password:
                raise ValueError("Для SMTP_USER необходимо задать SMTP_PASSWORD")
            smtp.login(settings.smtp_user, settings.smtp_password)
        smtp.send_message(message)
    return {"message_id": message["Message-ID"]}


def update_stock(order: Order) -> dict:
    """Зафиксировать складское движение по позициям, зарезервированным при создании."""
    if order.status == "cancelled":
        return {"status": "cancelled", "movements": []}
    return {
        "status": "applied",
        "movements": [
            {"product_id": item.product_id, "quantity_delta": -item.quantity}
            for item in order.order_items
        ],
    }


def generate_report(order: Order) -> dict:
    return {
        "order_id": order.id,
        "user_id": order.user_id,
        "status": order.status,
        "created_at": order.created_at.isoformat(),
        "total": str(order.total),
        "items": [
            {"product_id": item.product_id, "quantity": item.quantity, "price": str(item.price)}
            for item in order.order_items
        ],
    }


class QueueConsumer:
    QUEUE = ORDER_QUEUE
    ERROR_QUEUE = "order_processing_errors"

    def __init__(self, host: str | None = None, max_retries: int = settings.rabbitmq_max_attempts, queue_name: str = ORDER_QUEUE):
        if max_retries < 1:
            raise ValueError("Нужна хотя бы одна попытка обработки")
        self.host = host
        self.max_attempts = max_retries
        self.queue_name = queue_name
        self.connection: BlockingConnection | None = None
        self.channel: BlockingChannel | None = None

    def _log(self, event: str, **fields):
        save_log({"type": "rabbitmq", "event": event, "queue": self.queue_name, **fields})

    def connect(self) -> bool:
        try:
            self.connection = BlockingConnection(rabbitmq_parameters(self.host))
            self.channel = self.connection.channel()
            self.channel.queue_declare(queue=self.queue_name, durable=True)
            self.channel.queue_declare(queue=self.ERROR_QUEUE, durable=True)
            self.channel.basic_qos(prefetch_count=1)
            self.channel.confirm_delivery()
            return True
        except (AMQPError, OSError) as error:
            self._log("connection_failed", error=str(error))
            self.close()
            return False

    def _handle_task(self, task: str, order_id: int) -> bool:
        handlers = {
            "send_email": send_email,
            "update_stock": update_stock,
            "generate_report": generate_report,
        }
        with get_session() as session, session.begin():
            order = session.scalar(
                select(Order)
                .where(Order.id == order_id)
                .options(selectinload(Order.order_items), selectinload(Order.user))
                .with_for_update()
            )
            if order is None:
                raise ValueError(f"Заказ {order_id} не найден")
            if session.get(OrderTaskResult, (order_id, task)) is not None:
                return False
            result = handlers[task](order)
            session.add(OrderTaskResult(order_id=order_id, task=task, result=result))
        return True

    def process_message(
        self, ch: BlockingChannel, method: Basic.Deliver, properties: BasicProperties, body: bytes
    ) -> None:
        delivery_tag = method.delivery_tag
        if delivery_tag is None:
            raise ValueError("RabbitMQ не передал идентификатор доставки")

        headers = dict(properties.headers or {})
        retry_count = headers.get("x-retry-count", 0)
        if type(retry_count) is not int or retry_count < 0:
            retry_count = 0

        attempt = retry_count + 1
        context: dict[str, int | str] = {"attempt": attempt}
        try:
            message = json.loads(body)
            task = message["task"]
            order_id = message["order_id"]
            if not isinstance(task, str) or task not in ORDER_TASKS:
                raise ValueError("Некорректный тип задачи")
            if type(order_id) is not int or order_id < 1:
                raise ValueError("Некорректный тип задачи или идентификатор заказа")
            context.update(task=task, order_id=order_id)
            processed = self._handle_task(task, order_id)
        except Exception as error:
            logging.getLogger(__name__).exception("Ошибка обработки задачи")
            target_queue = self.ERROR_QUEUE if attempt >= self.max_attempts else self.queue_name
            self._log("attempt_failed", **context, error=str(error), next_queue=target_queue)
            # Если публикация не подтверждена, доставка остаётся без ack.
            ch.basic_publish(
                exchange="",
                routing_key=target_queue,
                body=body,
                mandatory=True,
                properties=pika.BasicProperties(
                    delivery_mode=2,
                    content_type=properties.content_type or "application/json",
                    message_id=properties.message_id,
                    headers={**headers, "x-retry-count": attempt},
                ),
            )
        else:
            self._log("processed" if processed else "duplicate", **context)

        ch.basic_ack(delivery_tag=delivery_tag)

    handle_message = process_message

    def close(self):
        connection, self.connection = self.connection, None
        self.channel = None
        if connection is not None and connection.is_open:
            try:
                connection.close()
            except (AMQPError, OSError) as error:
                self._log("connection_close_failed", error=str(error))

    def start_consuming(self):
        try:
            while True:
                if self.connect():
                    channel = self.channel
                    assert channel is not None
                    try:
                        channel.basic_consume(
                            queue=self.queue_name,
                            on_message_callback=self.process_message,
                            auto_ack=False,
                        )
                        self._log("consumer_started")
                        channel.start_consuming()
                    except (AMQPError, OSError) as error:
                        self._log("consumer_disconnected", error=str(error))
                    finally:
                        self.close()
                time.sleep(2)
        except KeyboardInterrupt:
            self._log("consumer_stopped")
        finally:
            self.close()


def process_message(
    ch: BlockingChannel, method: Basic.Deliver, properties: BasicProperties, body: bytes
) -> None:
    QueueConsumer().process_message(ch, method, properties, body)


def start_consumer(queue_name: str = ORDER_QUEUE):
    QueueConsumer(queue_name=queue_name).start_consuming()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    start_consumer()
