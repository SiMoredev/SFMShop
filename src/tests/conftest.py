import os

import pytest


# SQLAlchemy и настройки JWT загружаются при импорте приложения.
# Сервисы хранения подменяются в тестах, сетевые соединения здесь не нужны.
os.environ.setdefault("DB_HOST", "localhost")
os.environ.setdefault("DB_PORT", "5432")
os.environ.setdefault("DB_USER", "test")
os.environ.setdefault("DB_PASSWORD", "test")
os.environ.setdefault("DB_NAME", "test")
os.environ.setdefault("JWT_SECRET", "sfmshop-test-signing-key-only-for-tests")


@pytest.fixture
def anyio_backend():
    return "asyncio"
