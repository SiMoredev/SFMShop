import json
from typing import Any

import aio_pika
import aio_pika.exceptions
from aio_pika.abc import AbstractChannel, AbstractRobustConnection

from src.core.config import settings


class QueueProducer:

    QUEUE = 'order_processing'

    def __init__(self, host: str = settings.rabbitmq_host) -> None:
        self.host = host
        self.connection: AbstractRobustConnection | None = None
        self.channel: AbstractChannel | None = None

    async def connect(self) -> bool:
        try:
            self.connection = await aio_pika.connect_robust(host=self.host)
            self.channel = await self.connection.channel() 
            await self.channel.declare_queue(self.QUEUE, durable=True)
            return True
        except aio_pika.exceptions.AMQPError as error:
            print(f"Ошибка подключения к RabbitMQ: {error}")
            return False

    async def send_task(self, task_type: str, order_id: int, data: dict[str, Any]) -> bool:
        if self.channel is None or self.channel.is_closed:
            return False
        message = {**data, "task": task_type, "order_id": order_id}
        try:
            await self.channel.default_exchange.publish(
                aio_pika.Message(body=json.dumps(message).encode()),
                routing_key=self.QUEUE
            )
            return True
        except aio_pika.exceptions.AMQPError as error:
            print(f"Ошибка отправки: {error}")
            return False
        
    async def close(self):
        if self.connection is not None:
            await self.connection.close()