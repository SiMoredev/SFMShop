from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from src.dependencies import get_product_service, get_current_user
from src.schemas.product import ProductCreate
from src.services.log_service import log_service
from src.services.product_service import ProductService
from src.api.limiter import limiter
from src.core.constants import POSTGRES_INT32_MAX

router = APIRouter(prefix="/products", tags=["products"])

@router.post("/")
async def add_product(
    product: ProductCreate,
    service: ProductService = Depends(get_product_service),
    # current_user: User = Depends(get_current_user), для ролевки
    ):
    await service.add_product(product)

@router.get("/{product_id}")
@limiter.limit("10/minute")
async def get_product(
    request: Request,
    response: Response,
    product_id: int = Path(ge=1, le=POSTGRES_INT32_MAX),
    service: ProductService = Depends(get_product_service)
    ):
    product = await service.get_product(product_id)
    if product is None:
        raise HTTPException(status_code=404, detail=f"Товар {product_id} не найден")
    response.headers["Cache-Control"] = "max-age=3600"
    return product

@router.get("/")
@limiter.limit("10/minute")
async def get_products(
    request: Request,
    response: Response,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=100),
    service: ProductService = Depends(get_product_service),
    ):
    response.headers["Cache-Control"] = "max-age=3600"
    log_service.debug("Запрос списка товаров", skip=skip, limit=limit)
    products = await service.get_products(skip, limit)
    log_service.info("Товары получены", count=len(products))
    return products

@router.delete("/{product_id}", status_code=204)
@limiter.limit("3/minute")
async def delete_product(
    request: Request,
    product_id: int = Path(ge=1, le=POSTGRES_INT32_MAX),
    service: ProductService = Depends(get_product_service),
    ):
    await service.delete_product(product_id)
