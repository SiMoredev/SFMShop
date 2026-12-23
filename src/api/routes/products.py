from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response

from src.api.limiter import limiter
from src.core.config import settings
from src.core.constants import POSTGRES_INT32_MAX
from src.dependencies import get_product_service
from src.schemas.product import ProductCreate
from src.services.log_service import log_service
from src.services.product_service import ProductService

router = APIRouter(prefix="/products", tags=["products"])

@router.post("/")
async def add_product(
    product: ProductCreate,
    service: Annotated[ProductService, Depends(get_product_service)],
    # current_user: Annotated[User, Depends(get_current_user)], для ролевки
    ):
    await service.add_product(product)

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

@router.delete("/{product_id}", status_code=204)
@limiter.limit(settings.rate_limit_delete)
async def delete_product(
    request: Request,
    product_id: Annotated[int, Path(ge=1, le=POSTGRES_INT32_MAX)],
    service: Annotated[ProductService, Depends(get_product_service)],
    ):
    await service.delete_product(product_id)
