# Файл src/api/main.py
from fastapi import FastAPI, Depends, HTTPException, status, Request, BackgroundTasks
from fastapi.responses import JSONResponse
import uvicorn
from src.core.config import settings
from fastapi.testclient import TestClient
from src.database.queries_orm import (
    get_product_by_id,
    update_product, add_product, delete_product,
)
from src.schemas.order import LegacyOrderCreate
from src.core.exceptions import InsufficientStockError
from src.dependencies import engine, get_order_service, get_user_repository
from src.repositories.user_repository import UserRepository
from src.services.order_service import OrderService
from src.schemas.product import ProductCreate, ProductUpdate
from src.api.models.metaclasses import ModelRegistryMeta
from src.services.cache_service import CacheService
from src.services.log_service import save_log, init_logs_indexes
import traceback
import logging
from fastapi.concurrency import run_in_threadpool
from contextlib import asynccontextmanager
import asyncpg
import httpx
import os
from dotenv import load_dotenv
from fastapi.middleware.cors import CORSMiddleware
import time
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from src.api.routes import orders, products, users, auth, support, background
from src.api.limiter import limiter

load_dotenv()

db_pool: asyncpg.Pool | None = None
http_client: httpx.AsyncClient | None = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    await run_in_threadpool(init_logs_indexes)
    global db_pool, http_client

    # Создание пула БД и HTTP-клиента при старте
    db_pool = await asyncpg.create_pool(
        (
        f"postgresql://{os.getenv('DB_USER')}:{os.getenv('DB_PASSWORD')}@"
        f"{os.getenv('DB_HOST')}:{os.getenv('DB_PORT')}/{os.getenv('DB_NAME')}"
        ),
        min_size=10,
        max_size=20,
        command_timeout=10
        )
    http_client = httpx.AsyncClient(timeout=5.0)
    try:
        yield
    finally:
        await http_client.aclose()
        await db_pool.close()
        await engine.dispose()


app = FastAPI(lifespan=lifespan)
app.include_router(users.router, prefix="/api/v1")
app.include_router(orders.router, prefix="/api/v1")
app.include_router(products.router, prefix="/api/v1")
app.include_router(auth.router, prefix="/api/v1")
app.include_router(support.router, prefix="/api/v1")
app.include_router(background.router)

cache_service = CacheService()

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["*"],
    )


app.state.limiter = limiter
app.add_exception_handler(
    RateLimitExceeded,
    _rate_limit_exceeded_handler, #type: ignore[arg-type]
    )

logger = logging.getLogger(__name__)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    filename="app.log",
)

@app.middleware("http")
async def log_requests(request: Request, call_next):
    try:
        start_time = time.perf_counter()
        logger.info(f"Запрос: {request.method} {request.url.path}")
        response = await call_next(request)
        process_time = time.perf_counter() - start_time
        logger.info(f"Ответ: {response.status_code}, время: {process_time:.3f} сек")
        response.headers["X-Process-Time"] = str(process_time)
        return response
    except Exception:
        logger.exception("Необработанная ошибка")
        return JSONResponse(
            status_code=500,
            content={"detail": "Внутренняя ошибка сервера"},
        )

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    try:
        await run_in_threadpool(save_log, {
            "type": "error",
            "method": request.method,
            "endpoint": request.url.path,
            "status_code": 500,
            "message": str(exc),
            "error_type": type(exc).__name__,
            "traceback": "".join(traceback.format_exception(exc)),
        })
    except Exception:
        logger.exception("Не удалось записать ошибку в MongoDB")

    return JSONResponse(
        status_code=500,
        content={"detail": "Внутренняя ошибка сервера"},
    )


@app.post("/products", status_code=status.HTTP_201_CREATED)
def add_product_endpoint(product: ProductCreate, background_tasks: BackgroundTasks):
    new_product = add_product(product.name, product.price, product.stock)
    background_tasks.add_task(save_log, {
        "type": "event",
        "event": "product_created",
        "product_id": new_product,
        "price": float(product.price),
        "stock": product.stock
    })
    return new_product


@app.put("/products/{product_id}")
def update_product_endpoint(product_id: int, product_data: ProductUpdate):
    if get_product_by_id(product_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Товар не найден"
            )
    update_product(product_id, product_data.name, product_data.price, product_data.stock)
    return {"id": product_id, "message": "Товар обновлен"}


@app.delete("/products/{product_id}")
def delete_product_endpoint(product_id: int):
    deleted = delete_product(product_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Товар не найден"
            )
    return {"message": "Товар удален"}

@app.post("/orders", status_code=status.HTTP_201_CREATED)
async def create_order_endpoint(
    request: LegacyOrderCreate,
    service: OrderService = Depends(get_order_service),
    users: UserRepository = Depends(get_user_repository),
):
    if await users.get_by_id(request.user_id) is None:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    try:
        order = await service.create_order(
            user_id=request.user_id,
            product_id=request.product_id,
            quantity=request.quantity,
        )
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except InsufficientStockError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error

    return {
        "id": order.id,
        "user_id": order.user_id,
        "product_id": request.product_id,
        "quantity": request.quantity,
        "message": "Заказ создан",
    }


def test_api():
    client = TestClient(app)

    # Тест POST /products
    response = client.post("/products", json={"name": "Sweets", "price": 1000, "stock": 55})
    assert response.status_code == 201
    print(response.json())
    new_id = response.json()["id"]
    print("POST /products: OK")

    # Тест GET /products
    response = client.get("/products")
    assert response.status_code == 200
    print("GET /products: OK")

    # Тест GET /products/{id}
    response = client.get("/products/1")
    assert response.status_code == 200
    print("GET /products/1: OK")

    # Тест PUT /products/{id}
    response = client.put("/products/1", json={"name": "Bread", "price": 100, "stock": 10})
    assert response.status_code == 200
    print("PUT /products/1: OK")

    # Тест DELETE /products/{id}
    response = client.delete(f"/products/{new_id}")
    assert response.status_code == 200
    print(f"DELETE /products/{new_id}: OK")

    # Тест POST /orders
    response = client.post("/orders", json={"user_id": 1, "product_id": 2, "stock": 1})
    assert response.status_code == 201
    print("POST /orders: OK")

    # Тест GET /users
    response = client.get("/users")
    assert response.status_code == 200
    print("GET /users: OK")

    # Тест GET /users/1
    response = client.get("/users/1")
    assert response.status_code == 200
    print("GET /users/1: OK")

    # Тест POST /users
    response = client.post("/users", json={"name": "Andrey", "email": "andrey@yandex.ru"})
    assert response.status_code == 201
    print("POST /users: OK")

if __name__ == "__main__":
    test_api()
    print("Зарегистрированные классы:")
    for name, cls in ModelRegistryMeta._registry.items():
        print(f"  {name}: {cls}")
    print(ModelRegistryMeta._registry)
    uvicorn.run("src.api.main:app", reload=True)
