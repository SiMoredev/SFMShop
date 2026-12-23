from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    debug: bool = False
    api_base_url: str = "http://127.0.0.1:8000"
    cors_origins: list[str] = ["http://localhost:3000"]
    log_file: str = "app.log"
    log_level: str = "INFO"
    http_timeout: float = 5.0

    # Ключ проверяется при загрузке модуля авторизации, он не нужен Alembic и воркерам.
    jwt_secret: str | None = Field(default=None, repr=False)
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 15
    refresh_token_ttl_days: int = 7
    rate_limit_login: str = "5/minute"
    rate_limit_read: str = "10/minute"
    rate_limit_delete: str = "3/minute"
    rate_limit_storage_uri: str | None = Field(default=None, repr=False)

    db_user: str = Field(min_length=1)
    db_password: str = Field(min_length=1, repr=False)
    db_host: str = Field(min_length=1)
    db_port: int = 5432
    db_name: str = Field(min_length=1)
    db_primary_host: str | None = None
    db_primary_port: int | None = None
    db_replica_host: str | None = None
    db_replica_port: int = 5433
    db_pool_size: int = 10
    db_pool_max_size: int = 20
    db_command_timeout: float = 10
    default_user_password: str | None = Field(default=None, repr=False)

    redis_host: str = "localhost"
    redis_port: int = 6379
    redis_db: int = 0
    redis_backend_db: int = 1
    redis_limiter_db: int = 1
    redis_timeout: float = 0.5
    cache_ttl: int = 3600
    mongo_host: str = "localhost"
    mongo_port: int = 27017
    mongo_db: str = "sfmshop_logs"
    mongo_connect_timeout_ms: int = 1000
    mongo_socket_timeout_ms: int = 2000

    rabbitmq_url: str | None = Field(default=None, repr=False)
    rabbitmq_host: str = "localhost"
    rabbitmq_port: int = 5672
    rabbitmq_socket_timeout: float = 3
    rabbitmq_stack_timeout: float = 5
    rabbitmq_blocked_timeout: float = 5
    rabbitmq_max_attempts: int = 3
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_from: str = "orders@example.test"
    smtp_starttls: bool = False
    smtp_user: str | None = None
    smtp_password: str | None = Field(default=None, repr=False)
    smtp_timeout: float = 5

    llm_api_key: str = Field(default="ollama", repr=False)
    llm_base_url: str = "http://localhost:11434/v1"
    llm_model: str = "qwen2.5-coder:7b"
    llm_max_tokens: int = 1000
    llm_max_retries: int = 0
    llm_timeout: float = 60.0
    exchange_base_url: str = "https://api.exchangerate-api.com/v4/latest"
    exchange_fallback_urls: list[str] = [
        "https://api.currencyapi.com/v3/latest",
        "https://api.fixer.io/latest",
    ]
    exchange_max_retries: int = 3
    exchange_fallback_attempts: int = 2
    reviews_url: str = "https://api.reviews.sfmshop.ru/product"

    @property
    def database_url(self) -> URL:
        return URL.create(
            "postgresql+psycopg2",
            username=self.db_user,
            password=self.db_password,
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
        )

    @property
    def async_database_url(self) -> URL:
        return self.database_url.set(drivername="postgresql+asyncpg")

    def redis_url(self, db: int) -> str:
        return f"redis://{self.redis_host}:{self.redis_port}/{db}"


settings = Settings()
