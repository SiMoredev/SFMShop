# Асинхронная обработка заказов в SFMShop

Пошаговое объяснение кода и упражнения собраны в [учебном разборе](rabbitmq_orders_tutorial.md).

`POST /orders` возвращает `id`, `user_id`, `product_id`, `quantity` и `message`. Учебный маршрут принимает `user_id` в теле. Для запросов с JWT используй `POST /api/v1/orders/`.

FastAPI сохраняет заказ, резервирует товар и пишет `order.created` в PostgreSQL одной транзакцией. Отдельный producer читает outbox и публикует три задачи в `order_processing`. Если RabbitMQ выключен, API продолжает создавать заказы, а producer возобновляет отправку после восстановления брокера.

- `send_email` отправляет подтверждение на адрес покупателя через SMTP.
- `update_stock` сохраняет складское движение по зарезервированным позициям. Доступный остаток уменьшается при резервировании, поэтому движение в воркере учитывается отдельно.
- `generate_report` сохраняет JSON с суммой, статусом и позициями заказа в PostgreSQL.

Результаты доступны в таблице `order_task_results`.

```sql
SELECT task, result
FROM order_task_results
WHERE order_id = 1;
```

## Локальный запуск

```bash
brew install rabbitmq
brew services start rabbitmq
rabbitmq-plugins enable rabbitmq_management
rabbitmq-diagnostics -q ping
curl -fsS -o /dev/null http://localhost:15672
.venv/bin/alembic upgrade head
```

Открой [RabbitMQ Management](http://localhost:15672). Для локальной установки со стандартными настройками используй `guest` / `guest`. [Документация RabbitMQ](https://www.rabbitmq.com/docs/management).

Перед запуском подготовь PostgreSQL и параметры `DB_*` в `.env`. Для пустой базы сначала выполни `src/scripts/db.sql`, затем запусти миграции с заданным `DEFAULT_USER_PASSWORD`. Compose выполняет начальный SQL при создании пустого тома. Для почтового теста можно использовать локальный SMTP-приёмник Mailpit. Укажи `SMTP_HOST=127.0.0.1`, `SMTP_PORT=1025` и `SMTP_FROM=orders@example.test` в `.env`. Для сервера с STARTTLS и авторизацией задай `SMTP_STARTTLS=1`, `SMTP_USER` и `SMTP_PASSWORD`. При недоступном SMTP письмо проходит общий цикл повторов.

Для локального теста почты можно запустить только Mailpit командой `docker compose up -d mailpit` и смотреть письма в [Mailpit](http://localhost:8025). [Документация Mailpit](https://mailpit.axllent.org/docs/install/docker/).

В отдельных терминалах запусти API, producer и consumer.

```bash
.venv/bin/uvicorn src.api.main:app
.venv/bin/python -m src.services.queue_producer
.venv/bin/python -m src.services.queue_consumer
```

При необходимости задай `RABBITMQ_URL` или `RABBITMQ_HOST`. Для быстрой ручной проверки подставь идентификатор существующего заказа.

```bash
.venv/bin/python -c 'from src.services.queue_producer import send_message; assert send_message("order_processing", {"task": "generate_report", "order_id": 1})'
```

## Повторы и масштабирование

При временной ошибке consumer публикует сообщение обратно в очередь с увеличенным счётчиком. После третьей неудачной попытки сообщение попадает в `order_processing_errors`. Исходная доставка подтверждается после подтверждения новой публикации. Результат с ключом `(order_id, task)` защищает от повторного выполнения уже сохранённой задачи. SMTP допускает повтор письма, если процесс упал между приёмом письма сервером и фиксацией результата в PostgreSQL.

Для масштабирования запусти несколько процессов `queue_consumer` или используй Compose. В Compose SMTP по умолчанию направлен в Mailpit. Письма появляются в [локальном интерфейсе Mailpit](http://localhost:8025).

```bash
SFMSHOP_API_PORT=8001 RABBITMQ_MANAGEMENT_PORT=15673 docker compose up --build --scale consumer=3
```

В этой команде API доступен на порту 8001, а панель Compose на 15673. Панель Homebrew остаётся доступна на 15672.

`prefetch_count=1` ограничивает каждый воркер одной неподтверждённой доставкой. Параллельные воркеры могут обрабатывать разные заказы. В панели RabbitMQ проверь число consumers и очереди `order_processing` и `order_processing_errors`. События воркеров записываются через `save_log` в MongoDB с выводом в журнал процесса при её недоступности.
