import logging
from datetime import datetime, timedelta
from typing import Any

from pymongo import MongoClient
from pymongo.errors import PyMongoError

from src.core.config import settings


class LogService:
    """Записывает события приложения в файл и консоль."""

    def __init__(self) -> None:
        self.logger = logging.getLogger("src")

    def configure(self, log_file: str = "app.log", level: int | str = logging.INFO) -> None:
        self.logger.setLevel(level)
        if self.logger.handlers:
            return

        formatter = logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        self.logger.propagate = False
        console = logging.StreamHandler()
        console.setFormatter(formatter)
        self.logger.addHandler(console)
        try:
            file = logging.FileHandler(log_file, encoding="utf-8")
        except OSError:
            self.logger.warning("Не удалось открыть файл логов %s", log_file, exc_info=True)
        else:
            file.setFormatter(formatter)
            self.logger.addHandler(file)

    def _write(self, level: int, message: str, fields: dict, *, exc_info: bool = False) -> None:
        if fields:
            self.logger.log(level, "%s | %s", message, fields, exc_info=exc_info)
        else:
            self.logger.log(level, message, exc_info=exc_info)

    def debug(self, message: str, **fields) -> None:
        self._write(logging.DEBUG, message, fields)

    def info(self, message: str, **fields) -> None:
        self._write(logging.INFO, message, fields)

    def warning(self, message: str, **fields) -> None:
        self._write(logging.WARNING, message, fields)

    def error(self, message: str, **fields) -> None:
        self._write(logging.ERROR, message, fields)

    def exception(self, message: str, **fields) -> None:
        self._write(logging.ERROR, message, fields, exc_info=True)

    def critical(self, message: str, **fields) -> None:
        self._write(logging.CRITICAL, message, fields)


log_service = LogService()
logger = logging.getLogger(__name__)

client: MongoClient[dict[str, Any]] = MongoClient(
    host=settings.mongo_host,
    port=settings.mongo_port,
    serverSelectionTimeoutMS=settings.mongo_connect_timeout_ms,
    connectTimeoutMS=settings.mongo_connect_timeout_ms,
    socketTimeoutMS=settings.mongo_socket_timeout_ms,
)

db = client[settings.mongo_db]
logs_collection = db["logs"]


def init_logs_indexes():
    """Создать индексы. Вызывается при старте приложения, не при импорте."""
    try:
        logs_collection.create_index("timestamp", expireAfterSeconds=60 * 60 * 24 * 30)
    except PyMongoError:
        logger.warning("MongoDB недоступна, индексы логов не созданы")


def save_log(log_data):
    if "timestamp" not in log_data:
        log_data["timestamp"] = datetime.now()
    try:
        return logs_collection.insert_one(log_data).inserted_id
    except PyMongoError:
        # запасной вариант: обычный лог в консоль / файл
        logger.warning("MongoDB недоступна, лог: %s", log_data)
        return None

def get_logs_by_status_code(min_status, max_status):
    logs = logs_collection.find({
        "status_code": {"$gte": min_status, "$lt": max_status}
    })
    return list(logs)

def get_logs_by_date_range(start_date, end_date):
    logs = logs_collection.find({
        "timestamp": {"$gte": start_date, "$lt": end_date}
    })
    return list(logs)

def get_logs_by_ip(ip):
    logs = logs_collection.find({"ip": ip})
    return list(logs)

def get_logs_statistics():
    type_status = logs_collection.aggregate([
        {"$group": {"_id": "$type", "count": {"$sum": 1}}}
    ])
    status_stats = logs_collection.aggregate([
        {"$group": {"_id": "$status_code", "count": {"$sum": 1}}}
    ])

    return {
        "by_type": list(type_status),
        "by_status": list(status_stats),
        "total": logs_collection.count_documents({})
    }


# Тестирование
if __name__ == "__main__":

    logs_collection.insert_one({"type": "error", "message": "Сбой оплаты заказа", "status_code": 500, "timestamp": datetime.now()})
    logs_collection.insert_one({"type": "access", "endpoint": "/api/products", "status_code": 200, "timestamp": datetime.now()})
    logs_collection.insert_one({"type": "access", "endpoint": "/api/cart", "status_code": 404, "timestamp": datetime.now()})
    logs_collection.insert_one({"type": "error", "message": "Товар не найден", "status_code": 404})
    logs_collection.insert_one({"type": "access", "endpoint": "/api/orders", "status_code": 503})


    # Статистика
    stats = get_logs_statistics()
    print(f"Статистика: {stats}")
    
    # Поиск по статус-коду
    error_logs = get_logs_by_status_code(400, 500)
    print(f"Логов с ошибками: {len(error_logs)}")
    
    # Поиск по дате
    yesterday = datetime.now() - timedelta(days=1)
    today_logs = get_logs_by_date_range(yesterday, datetime.now())
    print(f"Логов за сегодня: {len(today_logs)}")