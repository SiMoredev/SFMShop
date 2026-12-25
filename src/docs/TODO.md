# SFMShop · Задачи

**Начни с [SFM-04](#api)** — заверши создание товара в роутере. Затем выполни SFM-03 → SFM-16 → SFM-18 → SFM-19. Номера задач сохранены.

| Приоритет | Задачи | Цель |
| --- | --- | --- |
| До публикации API | [SFM-04, 03, 16, 18, 19](#api) | Оставить только версионный API и убрать эндпоинты из main.py |
| Следом | [SFM-05 и 06](#postgresql), [SFM-07 и 08](#кеш) | Проверить транзакции и показывать актуальные остатки |
| Затем | [SFM-09–14](#rabbitmq), [SFM-15 и 17](#поддержка-проекта) | Проверить сбои очереди и упростить запуск приложения |

## Тесты оплаты

### SFM-01 · Проверить отказ при оплате чужого заказа

**Где** — [src/tests/test_order_operations.py](../tests/test_order_operations.py#L111). После `test_pay_order` добавь асинхронный тест `test_pay_order_rejects_foreign_order(order)` с `@pytest.mark.anyio`.

**Сценарий.** Заказ №42 принадлежит пользователю №1. Пользователь №99 пытается его оплатить. Сервис должен остановиться до обращения за балансом.

1. У фикстуры `order` поменяй только `status` на `"processing"`. Оставь `user_id=1`.
2. Как в `test_pay_order`, создай моки `orders` и `users` для `OrderRepository` и `UserRepository`. Передай их в `PaymentService(order_repo=orders, user_repo=users)`. Фикстура `service` здесь возвращает другой класс — `OrderService`.
3. Настрой `orders.get_by_id` на возврат `order`. Вызови `await payment.pay_order(order.id, user_id=99)`. Для проверки мока используй `cast(AsyncMock, users.get_by_id).assert_not_awaited()`.

- [x] **Приёмка.** Тест проверяет `ValueError` с текстом «Заказ 42 не найден», статус `processing` и отсутствие запроса к `users.get_by_id`. Заказ запрошен один раз с `(42, for_update=True)`.

### SFM-02 · Проверить, что повторная оплата не списывает деньги дважды

**Где** — [src/tests/test_order_operations.py](../tests/test_order_operations.py#L111). Рядом с `test_pay_order` добавь `test_pay_order_twice_charges_once(order)` с `@pytest.mark.anyio`.

1. Выставь заказу статус `processing`. Сумма в фикстуре уже равна `300.00`. Создай `User(id=1, balance=Decimal("700.00"))`.
2. Собери `PaymentService` с моками репозиториев, как в `test_pay_order`. Оба раза `orders.get_by_id` и `users.get_by_id` должны возвращать те же объекты заказа и пользователя.
3. Дважды вызови `await payment.pay_order(order.id, user_id=1)`. Проверь состояние после каждого вызова.

- [x] **Приёмка.** После первого вызова статус `paid`, баланс `400.00`. При второй попытке возникает `InvalidOrderError`, статус и баланс остаются прежними. Денег специально хватает на вторую оплату, чтобы нехватка средств не скрыла ошибку.

**Проверка обоих тестов** из корня проекта в активированном окружении

```bash
python -m pytest -q src/tests/test_order_operations.py -k pay_order
```

Исходно у `test_pay_order` три варианта. С двумя новыми тестами ожидается `5 passed`.

## API

**Цель.** В [src/api/main.py](../api/main.py) остаются создание приложения, подключение роутеров, `lifespan`, middleware и обработчики ошибок. Все прикладные маршруты объявлены в `src/api/routes/` и доступны только под `/api/v1`. Старые адреса убираем без перенаправлений. Служебные `/docs`, `/redoc` и `/openapi.json` сохраняем.

| Порядок | Было | Останется | Что сделать |
| --- | --- | --- | --- |
| SFM-04 | `POST /products` | `POST /api/v1/products/` | Доделать создание и перенести логирование |
| SFM-03 | `POST /orders` | `POST /api/v1/orders/` | Оставить оформление с JWT |
| SFM-16 | `PUT /products/{product_id}` | `PUT /api/v1/products/{product_id}` | Добавить обновление в роутер товаров |
| SFM-16 | `DELETE /products/{product_id}` | `DELETE /api/v1/products/{product_id}` | Добавить проверку отсутствующего товара |
| SFM-18 | `POST /orders/{order_id}/confirm` | `POST /api/v1/orders/{order_id}/confirm` | Подключить фоновый роутер с префиксом |
| SFM-19 | Старые URL у клиентов | `/api/v1/…` | Обновить запросы и документацию |

### SFM-04 · Сохранить товар и записать событие о создании

**Начни с репозитория.** Сейчас в `session.add()` попадает схема Pydantic. Обработчику нужен сохранённый товар с ID для ответа и фоновой задачи.

1. В [src/repositories/product_repository.py](../repositories/product_repository.py) в `ProductRepository.create` прими `ProductCreate`. Создай из полей схемы ORM-объект `Product`, добавь его в сессию, выполни `flush()` и верни `Product` с ID. Транзакцией управляет `get_session`.
2. В [src/services/product_service.py](../services/product_service.py) верни результат `product_repo.create` из `add_product`.
3. В [src/api/routes/products.py](../api/routes/products.py) доработай существующий `add_product`. Сохрани результат сервиса в `new_product`. Импортируй `save_log` из `src.services.log_service` и вызови `background_tasks.add_task` без `await`. Для `product_created` передай в `product_id` число `new_product.id`, сохрани цену и остаток. Верни товар с `status_code=201` и `response_model=ProductResponse`.
4. Удали `add_product_endpoint` и его декоратор из [src/api/main.py](../api/main.py). Оставь `save_log` для глобального обработчика ошибок.
5. В [src/tests/test_api.py](../tests/test_api.py) переведи `test_create_product` на `POST /api/v1/products/`. Подмени `get_product_service` через `dependency_overrides`, а `save_log` через `patch("src.api.routes.products.save_log")`. Убери оба старых патча из этого теста.
6. В [src/tests/test_postgres_integration.py](../tests/test_postgres_integration.py) добавь `test_create_and_read_product_v1` под флагом `RUN_POSTGRES_TESTS`. Используй тестовую PostgreSQL, подмени кеш и фоновую запись лога. Проверь чтение из БД по полученному ID.

- [ ] **Приёмка.** POST с `{"name":"Bread","price":"150.00","stock":10}` даёт `201` и товар с положительным `id`. GET по этому ID возвращает те же данные. Событие записано один раз с числовым ID. При цене 0 получаем `422` без записи товара и события. Старый `POST /products` даёт `404`.

### SFM-03 · Оставить создание заказа только с JWT

**Начни с [src/api/main.py](../api/main.py).** Удали `create_order_endpoint` вместе с `@app.post("/orders", ...)`. В [src/api/routes/orders.py](../api/routes/orders.py) уже есть `create_order`, который берёт `current_user.id` из авторизации. Второй обработчик не нужен.

1. В [src/schemas/order.py](../schemas/order.py) убери `LegacyOrderCreate` и неиспользуемый `AliasChoices`. Оставь `OrderCreate` с полями `product_id` и `quantity`.
2. В [src/tests/test_api.py](../tests/test_api.py) замени `test_create_legacy_order` проверками запроса без токена и попытки подменить владельца. С `auth_headers` пользователя №1 отправь `{"product_id":2,"quantity":1,"user_id":99}`. При текущей схеме лишнее поле игнорируется. Проверь, что `order_service.create_order` получил `user_id=1`.
3. Там же переведи `test_create_order_maps_service_errors`, `test_create_order_rejects_invalid_quantity` и `test_missing_product_prevents_order_creation` на `/api/v1/orders/` с `headers=auth_headers`. Убери `user_id` из обычных запросов. Сохрани проверки ошибок и существующий тест чтения созданного заказа.

- [ ] **Приёмка.** Старый `POST /orders` даёт `404`. Версионный POST без токена даёт `401` до вызова сервиса. С токеном заказ создаётся для его владельца и возвращается с `201`. Для отсутствующего товара ожидается `404`, нехватки остатка — `409`, нулевого количества — `422`.

### SFM-16 · Перенести обновление и удаление товара в версионный API

**Начни с [src/repositories/product_repository.py](../repositories/product_repository.py).** В роутере товаров уже есть DELETE. Добавить нужно только PUT.

1. В `ProductRepository` добавь `update_product`. Найди товар по ID, обнови `name`, `price` и `stock` из `ProductUpdate`, выполни `flush()` и верни товар или `None`, если он отсутствует. Из `delete_product` верни признак удаления строки.
2. В [src/services/product_service.py](../services/product_service.py) добавь `update_product` и верни результат `delete_product` из репозитория. В [src/api/routes/products.py](../api/routes/products.py) добавь `@router.put("/{product_id}")` с `ProductUpdate` и `ProductResponse`. В PUT и существующем DELETE возвращай `404`, если товар не найден.
3. В [src/api/main.py](../api/main.py) удали `update_product_endpoint` и `delete_product_endpoint` вместе с декораторами. Убери неиспользуемые импорты, включая прямой импорт из `queries_orm`. Сам модуль нужен другим частям проекта.
4. В [src/tests/test_api.py](../tests/test_api.py) обнови `test_update_and_delete_product`. Вместо подмены функций из `main` подмени `get_product_service`. Проверь товар №2 и отсутствующий товар №99 по адресам из таблицы.

- [ ] **Приёмка.** PUT с `{"name":"Bread","price":"150.00","stock":10}` возвращает `200` и обновлённый товар №2. DELETE возвращает `204` с пустым телом. Для №99 обе операции дают `404`. Старые PUT и DELETE дают `404`.

### SFM-18 · Проверить, что все прикладные маршруты доступны только под /api/v1

**Где** — [src/api/main.py](../api/main.py). У `app.include_router(background.router)` отсутствует `prefix="/api/v1"`. Добавь его при подключении. В [src/api/routes/background.py](../api/routes/background.py) оставь путь `/orders/{order_id}/confirm` без второго префикса.

1. Убедись, что в `main.py` больше нет обработчиков HTTP-запросов с `@app.get`, `@app.post`, `@app.put`, `@app.patch` или `@app.delete`. Сохрани `@app.middleware` и `@app.exception_handler`.
2. В [src/tests/test_api.py](../tests/test_api.py) добавь `test_only_versioned_api_routes`. Проверь, что каждый путь из `main.app.openapi()["paths"]` начинается с `/api/v1/` и все пять пар «метод + новый путь» из таблицы присутствуют.
3. Параметризуй запросы по пяти старым адресам из таблицы с конкретными ID и `follow_redirects=False`. Для теста нового подтверждения подмени `src.api.routes.background.send_confirmation_email`, чтобы не ждать пять секунд.

- [ ] **Приёмка.** Все пять старых запросов дают `404` без редиректа. `POST /api/v1/orders/42/confirm` даёт `200`. В Swagger нет дублирующихся операций и путей без версии. Служебные страницы открываются.

**Проверка API** из корня проекта в активированном окружении

```bash
python -m pytest -q src/tests/test_api.py
```

### SFM-19 · Обновить клиентов и примеры запросов

1. В [src/templates/admin.html](../templates/admin.html) поменяй оба `fetch` на `/api/v1/products/`. Для списка передавай `skip` вместо `offset` и сохрани `limit`.
2. В [src/services/async_service.py](../services/async_service.py) обнови `fetch_order_details_async` на `GET /api/v1/orders/{order_id}` с Bearer-токеном от вызывающего кода. Обнови проверки `session.get` и вызовы в `test_async_http_helpers` в [src/tests/test_external_clients.py](../tests/test_external_clients.py). В `src/lessons/lesson_web.py` и `lesson_async.py` обнови обращения к каталогу через `settings.api_base_url`.
3. В `src/docs/` исправь команды и описания в `deployment.md`, `kubernetes_deployment.md`, `rabbitmq_orders.md`, `rabbitmq_orders_tutorial.md` и `testing_approach.md`. Покажи `POST /api/v1/orders/` с `Authorization: Bearer $TOKEN` и телом `{"product_id":2,"quantity":1}`. Для ответа используй `items` из `OrderResponse`.
4. В [src/docs/rest_api_design.md](rest_api_design.md) сверь опубликованные пути и методы со Swagger. Отдели запланированные операции от доступных.

- [ ] **Приёмка.** Форма создания показывает ID, список запрашивает нужную страницу. Тест клиента проверяет версионный URL и заголовок с тестовым токеном. В инструкциях по запуску нет запросов к удалённым маршрутам или реальных токенов.

## PostgreSQL

### SFM-05 · Проверить покупку последней единицы двумя клиентами

**Где** — [src/tests/test_postgres_integration.py](../tests/test_postgres_integration.py). Добавь `test_only_one_order_gets_last_item` под тем же условием `RUN_POSTGRES_TESTS=1`, что и соседние тесты. CI уже готовит отдельную PostgreSQL с миграциями.

1. Создай отдельный товар с остатком 1 и зафиксируй его до запросов. Подмени `get_current_user` существующим тестовым пользователем. Оставь реальный `get_session`, чтобы каждый запрос получил свою транзакцию.
2. Через `httpx.AsyncClient` с `ASGITransport(app=app)` запусти одновременно два `POST /api/v1/orders/` через `asyncio.gather`. В обоих телах передай ID нового товара и `quantity=1`.
3. В новой сессии проверь записи по ID этого товара и созданного заказа. Удали данные своего теста после проверки.

- [ ] **Приёмка.** В любом порядке приходят `201` и `409`. Остаток равен 0. Созданы ровно один заказ, одна позиция и одно событие `order.created` с его `payload.order_id`.

### SFM-06 · Проверить откат заказа при ошибке записи события

**Где** — [src/tests/test_postgres_integration.py](../tests/test_postgres_integration.py). Добавь `test_outbox_failure_rolls_back_order` с `RUN_POSTGRES_TESTS=1` на отдельной тестовой PostgreSQL.

1. Сохрани тестовый товар с остатком 5. Собери `OrderService` с `OrderRepository`, `ProductRepository` и `OutboxRepository` на одной сессии.
2. Подмени только `outbox_repo.create` на `AsyncMock(side_effect=RuntimeError("outbox failed"))`. Внутри `session.begin()` вызови `create_order` для существующего пользователя и двух единиц товара. Расположи `pytest.raises` снаружи блока транзакции, чтобы сессия увидела исключение и откатила изменения.
3. Открой новую сессию и сравни данные с состоянием до вызова. Удали тестовый товар.

- [ ] **Приёмка.** Возникла именно ошибка `outbox failed`. Остаток равен 5. В `orders`, `order_items` и `outbox_events` нет новых строк этого заказа.

## Кеш

### SFM-07 · Обновлять каталог после создания, изменения и удаления товара

**Проблема.** Если клиент уже открывал каталог, Redis может вернуть старый список или карточку удалённого товара. Для проверки через API сначала выполни SFM-04 и SFM-16.

**Где и что изменить**

- В [src/services/product_service.py](../services/product_service.py#L12) для `add_product` запланируй сброс страниц через `cache.invalidate_products_cache()`. Для `update_product` и `delete_product` добавь также `cache.invalidate_product_cache(product_id)`. Оба метода уже есть у `CacheService`.
- В [src/dependencies.py](../dependencies.py#L36) в `get_session` выполняй отложенные сбросы для текущего запроса после успешного выхода из `session.begin()` и до закрытия сессии. Для списка сбросов используй `session.info` этой сессии. При откате пропускай их.
- В [src/tests/test_application_services.py](../tests/test_application_services.py#L88) добавь проверки для создания, обновления и удаления. В `src/tests/test_postgres_integration.py` проверь поведение при откате.

- [ ] **Приёмка.** При работающем Redis предварительно закешированный пустой список после добавления содержит новый товар. После PUT новая цена видна в карточке и списке. После удаления товар исчезает из списка, запрос карточки даёт `404`. При откате транзакции сбросы не вызываются.

### SFM-08 · Показывать актуальный остаток после заказа и отмены

**Где** — [src/services/order_service.py](../services/order_service.py#L30), методы `create_order` и `cancel_order`. Используй механизм сброса после успешной транзакции из SFM-07.

**Что изменить.** При резервировании пометь для сброса карточку купленного товара и страницы каталога. При отмене собери все `product_id` из `order.order_items`. Страницы достаточно сбросить один раз. В [src/tests/test_order_operations.py](../tests/test_order_operations.py) добавь проверки для покупки и отмены двух позиций.

- [ ] **Приёмка.** При исходном остатке 5 и покупке двух единиц повторные GET карточки и списка показывают 3, после отмены — 5. При отмене заказа с товарами №2 и №7 обновляются обе карточки. Отказ в отмене оплаченного заказа не сбрасывает кеш.

## RabbitMQ

### SFM-09 · Проверить повторную публикацию после сбоя на второй задаче

**Где** — [src/tests/test_order_queue.py](../tests/test_order_queue.py#L14). Добавь `test_producer_retries_partial_publish`. Брокер не нужен.

**Сценарий.** Создай `QueueProducer()` и `Order(id=42, user_id=1)`. Подмени у экземпляра `send_order_task` моком с результатами `[True, False, True, True, True]`. Дважды вызови `send_order_tasks(order, event_id=17)`.

- [ ] **Приёмка.** Первый вызов возвращает `False`, второй — `True`. Мок получил ровно пять задач в порядке `send_email → update_stock → send_email → update_stock → generate_report`. У всех один и тот же ID события.

### SFM-10 · Ставить отметку о публикации только после отправки всех задач

**Где** — [src/services/queue_producer.py](../services/queue_producer.py#L113), функция `publish_pending_orders`. Вынеси обработку одного события из бесконечного цикла в `publish_next_order(session, producer)`. Оставь цикл, ожидание и управление соединением снаружи. Сохрани блокировку `SKIP LOCKED`.

**Тест** — в [src/tests/test_order_queue.py](../tests/test_order_queue.py) добавь `test_partial_publish_keeps_event_pending`. Дважды передай через мок сессии событие №17 с `payload={"order_id":42}` и существующий заказ №42. Пусть `producer.send_order_tasks` вернёт сначала `False`, затем `True`.

- [ ] **Приёмка.** После сбоя `published_at` остаётся `None`. После успешного повтора у того же события появляется время публикации. Когда событий нет, отправок нет.

### SFM-11 · Проверить восстановление после временной ошибки SMTP

**Где** — [src/tests/test_order_queue.py](../tests/test_order_queue.py#L63). Добавь `test_consumer_recovers_after_temporary_error(consumer, monkeypatch)`.

**Сценарий.** Подмени `consumer._handle_task` моком с `side_effect=[RuntimeError("SMTP недоступен"), True]`. Вызови `process_message` для `{"task":"send_email","order_id":42}` с меткой доставки 1. Во второй вызов передай тело и свойства из первого `basic_publish`, метку поменяй на 2.

- [ ] **Приёмка.** Одна повторная публикация в `order_processing` с `x-retry-count=1`. Обе доставки подтверждены ровно по одному разу. В `order_processing_errors` ничего не отправлено.

### SFM-12 · Воспроизвести повтор письма при сбое после отправки

**Где** — [src/tests/test_order_queue.py](../tests/test_order_queue.py#L97). Добавь `test_email_can_repeat_after_commit_failure`. Настрой моки сессии и `queue_consumer.send_email` по примеру `test_consumer_skips_email_when_result_already_exists`.

**Сценарий.** Дважды вызови `consumer._handle_task("send_email", 42)`. Заказ существует, сохранённого результата пока нет. В первый раз сымитируй ошибку при выходе из `session.begin()` после успешной отправки. Вторая транзакция завершается успешно. Используй мок почты.

- [ ] **Приёмка.** Тест воспроизводит два вызова отправки при одной успешной транзакции. В [src/docs/rabbitmq_orders.md](rabbitmq_orders.md) опиши, как проверить письмо перед ручным повтором. Одинаковый `Message-ID` сам по себе не предотвращает повторную доставку.

### SFM-13 · Проверить восстановление очереди на локальном стенде

**Где** — локальный Docker Compose с запущенными API, PostgreSQL, producer, consumer и почтой в [Mailpit](http://localhost:8025). Результат запиши в [src/docs/rabbitmq_orders.md](rabbitmq_orders.md) под заголовком «Проверка восстановления». Используй только тестовые данные.

1. В [Swagger](http://localhost:8000/docs) получи `access_token` через `POST /api/v1/auth/login`, вставь его в Authorize и создай заказ через `POST /api/v1/orders/` с ID доступного товара и `quantity=1`. Запиши ID заказа. В `order_task_results` по этому ID ожидаются `send_email`, `update_stock`, `generate_report`. В Mailpit должно быть одно письмо для этого заказа.
2. Выполни `docker compose stop rabbitmq`. Создай ещё один заказ. Проверь `201` и пустое `published_at` у строки `outbox_events`, где `payload->>'order_id'` совпадает с новым ID. Снова включи брокер командой `docker compose start rabbitmq`, даже если проверка не прошла.
3. Дождись заполнения `published_at`. В [панели RabbitMQ](http://localhost:15672) отправь в `order_processing` сообщение `{"task":"send_email","order_id":42}`, заменив 42 на ID второго заказа. Затем повтори с `"task":"bad"`.

- [ ] **Приёмка.** Для второго заказа без повторного POST получены три результата. В логах consumer в MongoDB повтор письма отмечен как `duplicate`, число писем для заказа осталось равным одному. Неизвестная задача попала в `order_processing_errors` с `x-retry-count=3` при стандартном лимите попыток.

### SFM-14 · Добавить инструкцию для разбора зависших задач

**Где** — [src/docs/rabbitmq_orders.md](rabbitmq_orders.md), новый раздел «Если заказ создан, а письмо не пришло».

**Что добавить.** Приведи SQL для возраста самого старого события `order.created` с `published_at IS NULL` по полю `created_at`. Покажи, где в панели RabbitMQ увидеть размер `order_processing_errors`, как найти последнюю ошибку `attempt_failed` по `order_id` и `task` и проверить `order_task_results` и Mailpit перед повтором одной задачи.

- [ ] **Приёмка.** По инструкции на тестовом стенде можно отличить остановку producer от сбоя consumer и повторить одну исправленную задачу без повторного создания заказа и очистки всей очереди.

## Поддержка проекта

### SFM-15 · Убрать лишние подключения при запуске API

**Где** — [src/api/main.py](../api/main.py#L41), функция `lifespan`. Глобальные `db_pool` и `http_client` создаются и закрываются, но обработчики их не используют.

**Что изменить.** Удали эти переменные, их инициализацию, закрытие и лишние импорты. Сохрани настройку логов и `engine.dispose()`. При остановке закрой общий `redis_client` из `src.services.cache_service` через `aclose()`.

- [ ] **Приёмка.** В [src/tests/test_api.py](../tests/test_api.py#L46) добавь `test_lifespan_closes_resources`. Дважды войди в `TestClient(main.app)` через `with`, подменив `init_logs_indexes` и методы закрытия. Оба ресурса закрываются по одному разу за цикл. Фикстура `client` здесь отключает настоящий `lifespan`, поэтому создай клиент внутри теста.

### SFM-17 · Оставить деплой ручным до подключения кластера

**Проблема.** Сейчас каждый push в `main` запускает `deploy`, который падает без `KUBE_CONFIG` даже после успешных тестов.

**Где** — [.github/workflows/ci-cd.yml](../../.github/workflows/ci-cd.yml#L63). Добавь событие `workflow_dispatch`. В условии `deploy` разреши только ручной запуск из `main`. Сохрани зависимость от `quality` и `test`, проверку секрета и окружение `production`. Обнови описание запуска в `README.md` и в трёх документах из `src/docs` — `deployment.md`, `infrastructure_plan.md`, `kubernetes_deployment.md`.

- [ ] **Приёмка.** При push и pull request в `main` запускаются проверки, `deploy` получает статус `skipped`. При ручном запуске из другой ветки деплой также пропускается. Для проверки этих условий доступ к кластеру и передача секрета не нужны.

## Готово

- [x] [Отмена оплаченного заказа](../tests/test_order_operations.py#L166) сохраняет статус и остаток.
- [x] [Отмена заказа с двумя позициями](../tests/test_order_operations.py#L176) возвращает на склад каждую позицию ровно один раз.
- [x] [Обработка пустого заказа](../tests/test_order_operations.py#L192) завершается ошибкой без смены статуса.
- [x] [Доступ к заказу](../tests/test_order_operations.py#L213) проверен для владельца, другого пользователя и отсутствующего заказа.
- [x] [Тесты RabbitMQ](../tests/test_order_queue.py) проверяют обычную публикацию, недоступность брокера, подтверждения, третью ошибку и пропуск уже сохранённого результата.

**Границы работ.** Учебные модели `src/api/models` нужны калькулятору и тестам. Отдельный движок `src/services/async_service.py` используется в учебном сценарии вне API. Их перенос пока не требуется. Задержку между повторами RabbitMQ стоит добавить, если временные сбои исчерпывают все три попытки до восстановления сервиса.
