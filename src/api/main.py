# Файл src/api/main.py
import logging
import time
import traceback
from contextlib import asynccontextmanager
from typing import Annotated

import asyncpg
import httpx
import uvicorn
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from src.api.limiter import limiter
from src.api.models.metaclasses import ModelRegistryMeta
from src.api.routes import auth, background, orders, products, support, users
from src.core.config import settings
from src.core.exceptions import InsufficientStockError
from src.database.queries_orm import (
    add_product,
    delete_product,
    get_product_by_id,
    update_product,
)
from src.dependencies import engine, get_order_service, get_user_repository
from src.repositories.user_repository import UserRepository
from src.schemas.order import LegacyOrderCreate
from src.schemas.product import ProductCreate, ProductUpdate
from src.services.cache_service import CacheService
from src.services.log_service import init_logs_indexes, log_service, save_log
from src.services.order_service import OrderService

db_pool: asyncpg.Pool | None = None
http_client: httpx.AsyncClient | None = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    log_service.configure(
        log_file=settings.log_file,
        level=settings.log_level.upper(),
    )
    await run_in_threadpool(init_logs_indexes)
    global db_pool, http_client

    # Создание пула БД и HTTP-клиента при старте
    db_pool = await asyncpg.create_pool(
        user=settings.db_user,
        password=settings.db_password,
        host=settings.db_host,
        port=settings.db_port,
        database=settings.db_name,
        min_size=settings.db_pool_size,
        max_size=settings.db_pool_max_size,
        command_timeout=settings.db_command_timeout,
    )
    http_client = httpx.AsyncClient(timeout=settings.http_timeout)
    try:
        yield
    finally:
        await http_client.aclose()
        await db_pool.close()
        await engine.dispose()


app = FastAPI(lifespan=lifespan, debug=settings.debug)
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

@app.middleware("http")
async def log_requests(request: Request, call_next):
    start_time = time.perf_counter()
    log_service.debug("Входящий HTTP-запрос", method=request.method, path=request.url.path)
    try:
        response = await call_next(request)
    except Exception as error:
        logging.getLogger(__name__).exception("Ошибка обработки запроса")
        response = await global_exception_handler(request, error)

    process_time = time.perf_counter() - start_time
    log_service.info(
        "HTTP-запрос завершён",
        method=request.method,
        path=request.url.path,
        status_code=response.status_code,
        duration_ms=round(process_time * 1000, 2),
    )
    response.headers["X-Process-Time"] = str(process_time)
    return response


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
        logging.getLogger(__name__).exception("Не удалось записать ошибку в MongoDB")

    return JSONResponse(
        status_code=500,
        content={"detail": "Внутренняя ошибка сервера"},
    )


@app.post("/products", status_code=status.HTTP_201_CREATED)
def add_product_endpoint(product: ProductCreate, background_tasks: BackgroundTasks):
    new_product = add_product(product.name, product.price, product.stock)
    log_service.info("Товар создан", product_id=new_product["id"])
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
    service: Annotated[OrderService, Depends(get_order_service)],
    users: Annotated[UserRepository, Depends(get_user_repository)],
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


if __name__ == "__main__":
    print("Зарегистрированные классы:")
    for name, cls in ModelRegistryMeta._registry.items():
        print(f"  {name}: {cls}")
    print(ModelRegistryMeta._registry)
    uvicorn.run("src.api.main:app", reload=True)
