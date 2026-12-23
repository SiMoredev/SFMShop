import re
from pathlib import Path

from src.core.config import Settings


def test_example_documents_all_settings():
    example = Path(__file__).resolve().parents[2] / ".env.example"
    keys = re.findall(r"^(?:# )?([A-Z_]+)=", example.read_text(), re.MULTILINE)
    assert {field.upper() for field in Settings.model_fields} <= set(keys)


def test_database_urls_preserve_credentials(monkeypatch):
    monkeypatch.setenv("DB_PASSWORD", "test@:/%#")
    monkeypatch.setenv("DB_PORT", "6543")
    config = Settings()
    assert config.database_url.drivername == "postgresql+psycopg2"
    assert config.async_database_url.drivername == "postgresql+asyncpg"
    for url in (config.database_url, config.async_database_url):
        assert url.password == "test@:/%#"
        assert url.port == 6543
    assert "test@:/%#" not in repr(config)


def test_environment_overrides_dotenv(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("REDIS_HOST=file-host\nREDIS_PORT=6380\n")
    monkeypatch.setenv("REDIS_HOST", "process-host")
    monkeypatch.delenv("REDIS_PORT", raising=False)
    config = Settings(_env_file=env_file)
    assert config.redis_url(1) == "redis://process-host:6380/1"
