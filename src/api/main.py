# Файл src/api/main.py
import logging
import time
import traceback
from contextlib import asynccontextmanager

import asyncpg
import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from src.api.limiter import limiter
from src.api.models.metaclasses import ModelRegistryMeta
from src.api.routers import api_router
from src.core.config import settings
from src.dependencies import engine
from src.services.log_service import init_logs_indexes, log_service, save_log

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
app.include_router(api_router)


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


if __name__ == "__main__":
    print("Зарегистрированные классы:")
    for name, cls in ModelRegistryMeta._registry.items():
        print(f"  {name}: {cls}")
    print(ModelRegistryMeta._registry)
    uvicorn.run("src.api.main:app", reload=True)