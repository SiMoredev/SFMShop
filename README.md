# SFMShop

Учебный интернет-магазин на FastAPI. API управляет пользователями, товарами и заказами. Помощник отвечает на вопросы о доставке, возвратах и статусе заказа.

Для разработки нужны Python 3.13 и Docker с Compose. Команды ниже выполняются из корня проекта в терминале macOS или Linux.

## Окружение разработчика

Создайте виртуальное окружение и установите зависимости.

```bash
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
```

[requirements-dev.txt](requirements-dev.txt) подключает [requirements.txt](requirements.txt) и добавляет инструменты тестирования и проверки кода. Docker устанавливает только рабочие зависимости. При добавлении библиотеки укажите её в соответствующем файле вручную.

## Настройка приложения

Если файла `.env` ещё нет, создайте его из [шаблона](.env.example).

```bash
cp -n .env.example .env
```

Заполните три пустых поля в `.env`. Для каждого используйте отдельное случайное значение.

| Переменная | Назначение |
| --- | --- |
| `DB_PASSWORD` | Пароль PostgreSQL при создании базы |
| `DEFAULT_USER_PASSWORD` | Начальный пароль учебных пользователей при первой миграции |
| `JWT_SECRET` | Ключ подписи JWT для API |

Чтобы получить три значения, выполните команду и перенесите строки в соответствующие поля.

```bash
python -c 'import secrets; print(*(secrets.token_hex(32) for _ in range(3)), sep="\n")'
```

Файл `.env` содержит секреты и исключён из Git. [Settings](src/core/config.py) читает его из корня проекта. Переменные процесса имеют приоритет.

## Запуск через Docker Compose

```bash
docker compose up --build
```

При первом запуске PostgreSQL создаёт начальные таблицы и тестовые данные из [db.sql](src/scripts/db.sql). Затем сервис `migrate` применяет миграции Alembic. После их завершения стартует API. Compose также запускает Redis, MongoDB, RabbitMQ, обработчики очереди и Mailpit.

Откройте [Swagger UI](http://127.0.0.1:8000/docs) и выполните `GET /api/v1/products/`. Ожидается ответ `200` со списком товаров. Тестовые письма доступны в [Mailpit](http://127.0.0.1:8025).

Для остановки выполните `docker compose down`. Данные PostgreSQL сохраняются в томе `shop_data`. Изменение `DB_PASSWORD` в файле не меняет пароль уже созданной базы.

### Помощник

Для реальных запросов задайте `LLM_BASE_URL`, `LLM_MODEL` и `LLM_API_KEY` до запуска контейнеров. Шаблон рассчитан на Ollama. Если Ollama работает на хосте Docker Desktop, укажите `LLM_BASE_URL=http://host.docker.internal:11434/v1`. Внутри контейнера `localhost` указывает на сам контейнер. Автотестам доступ к модели не нужен.

## Тестирование

В активированном виртуальном окружении запустите тесты с отчётом о покрытии.

```bash
python -m pytest -q src/tests --cov=src --cov-report=term-missing
```

Обычный запуск не требует Docker. Два теста PostgreSQL пропускаются, пока не задано `RUN_POSTGRES_TESTS=1`. В CI для них создаётся отдельная PostgreSQL 16, загружается `db.sql` и выполняется `alembic upgrade head`. Цель проекта — покрытие выше 80%. Параметры отчёта заданы в [.coveragerc](.coveragerc).

Перед отправкой изменений проверьте стиль и типы.

```bash
ruff check src/
mypy src/ --ignore-missing-imports
```

## CI/CD

[GitHub Actions](.github/workflows/ci-cd.yml) запускает проверки при каждом push, а также при pull request в `main`. После успешных проверок при push в `main` задача деплоя публикует образ в GHCR и обновляет приложение в Kubernetes. Для неё требуются настроенный кластер, доступ к образу и секрет `KUBE_CONFIG` в окружении `production`.

## Документация

- [Задачи SFMShop с приоритетами и критериями приёмки](src/docs/TODO.md)
- [Как запускать тесты и читать отчёт о покрытии](src/docs/testing_approach.md)
- [Выбор хостинга для учебного стенда](src/docs/hosting_comparison.md)
- [Развёртывание, проверка и откат](src/docs/deployment.md)
- [Схема инфраструктуры и план развития](src/docs/infrastructure_plan.md)
