import asyncio
import json
import logging

import aio_pika
import aio_pika.exceptions
from aio_pika.abc import AbstractChannel, AbstractRobustConnection

from src.core.config import settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

async def send_email(order_id: int, user_id: int):
    """Уведомление о заказе (учебная заглушка вместо почтового сервиса)"""
    await asyncio.to_thread(
        logger.info,
        f"Письмо о заказе {order_id} для пользователя {user_id}"
        )

class QueueConsumer:

    QUEUE = 'order_processing'
    ERROR_QUEUE = 'order_processing_errors'

    def __init__(self, host: str = settings.rabbitmq_host, max_retries: int = 3) -> None:
        self.host = host
        self.connection: AbstractRobustConnection | None = None
        self.channel: AbstractChannel | None = None
        self.max_retries = max_retries

    async def connect(self) -> bool:
        try:
            self.connection = await aio_pika.connect_robust(host=self.host)
            self.channel = await self.connection.channel(
                publisher_confirms=True,
                on_return_raises=True
            )
            await self.channel.declare_queue(self.QUEUE, durable=True)
            await self.channel.declare_queue(self.ERROR_QUEUE, durable=True)
            return True
        except aio_pika.exceptions.AMQPError as error:
            print(f"Ошибка подключения к RabbitMQ: {error}")
            return False

    async def handle_message(self, message):
        headers = message.headers or {}
        retry_count = headers.get('x-retry-count', 0)

        try:
            payload = json.loads(message.body)
            task = payload.get("task")
            order_id = payload.get("order_id")

            if task == "send_email":
                await send_email(order_id, payload["user_id"])
            else:
                raise ValueError(f"Неизвестная задача: {task}")

            await message.ack()
            logger.info(f"Задача {task} для заказа {order_id} обработана")

        except Exception:
            logger.exception("Ошибка обработки задачи")

            if retry_count < self.max_retries:
                retry_count += 1
                await asyncio.sleep(2 ** retry_count)
                target_queue = self.QUEUE
            else:
                target_queue = self.ERROR_QUEUE

            if self.channel is None:
                raise RuntimeError("Канал RabbitMQ не открыт")

            await self.channel.default_exchange.publish(
                aio_pika.Message(
                    body=message.body,
                    headers={**headers, "x-retry-count": retry_count},
                    delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                ),
                routing_key=target_queue,
                mandatory=True,
            )
            await message.ack()

            

    async def start_consuming(self):
        if not await self.connect():
            return False
    
        if self.channel is None or self.connection is None:
            return False
        
        try:
            queue = await self.channel.declare_queue(self.QUEUE, durable=True)
            await queue.consume(self.handle_message)

            logger.info("Ожидание сообщений в очереди %s", self.QUEUE)
            await asyncio.Event().wait()
        finally:
            await self.connection.close()