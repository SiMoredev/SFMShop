from typing import Annotated

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Path,
    Query,
    Request,
    Response,
)
from starlette import status

from src.api.limiter import limiter
from src.core.config import settings
from src.core.constants import POSTGRES_INT32_MAX
from src.dependencies import get_product_service
from src.schemas.product import ProductCreate, ProductResponse, ProductUpdate
from src.services.log_service import log_service, save_log
from src.services.product_service import ProductService

router = APIRouter(prefix="/products", tags=["products"])

@router.post("/", status_code=status.HTTP_201_CREATED, response_model=ProductResponse)
async def add_product(
    product: ProductCreate,
    service: Annotated[ProductService, Depends(get_product_service)],
    # current_user: Annotated[User, Depends(get_current_user)], для ролевки
    background_tasks: BackgroundTasks
    ):
    new_product = await service.add_product(product)
    log_service.info("Товар создан", product_id=new_product.id)
    background_tasks.add_task(save_log, {
        "type": "event",
        "event": "product_created",
        "product_id": new_product.id,
        "price": float(product.price),
        "stock": product.stock
    })
    return new_product

@router.get("/{product_id}")
@limiter.limit(settings.rate_limit_read)
async def get_product(
    request: Request,
    response: Response,
    product_id: Annotated[int, Path(ge=1, le=POSTGRES_INT32_MAX)],
    service: Annotated[ProductService, Depends(get_product_service)]
    ):
    product = await service.get_product(product_id)
    if product is None:
        raise HTTPException(status_code=404, detail=f"Товар {product_id} не найден")
    response.headers["Cache-Control"] = "max-age=3600"
    return product

@router.get("/")
@limiter.limit(settings.rate_limit_read)
async def get_products(
    request: Request,
    response: Response,
    service: Annotated[ProductService, Depends(get_product_service)],
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=100),
    ):
    response.headers["Cache-Control"] = "max-age=3600"
    log_service.debug("Запрос списка товаров", skip=skip, limit=limit)
    products = await service.get_products(skip, limit)
    log_service.info("Товары получены", count=len(products))
    return products


@router.put("/{product_id}")
async def update_product_endpoint(
    request: Request,
    new_product_data: ProductUpdate,
    service: Annotated[ProductService, Depends(get_product_service)],
    product_id: Annotated[int, Path(ge=1, le=POSTGRES_INT32_MAX)]
    ):
    if await service.get_product(product_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Товар не найден"
            )
    await service.update_product(product_id, new_product_data)
    return {"id": product_id, "message": "Товар обновлен"}


@router.delete("/{product_id}", status_code=204)
@limiter.limit(settings.rate_limit_delete)
async def delete_product(
    request: Request,
    product_id: Annotated[int, Path(ge=1, le=POSTGRES_INT32_MAX)],
    service: Annotated[ProductService, Depends(get_product_service)],
    ):
    if not await service.delete_product(product_id):
        raise HTTPException(status_code=404, detail=f"Товар {product_id} не найден")
