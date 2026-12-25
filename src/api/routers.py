from fastapi import APIRouter

from src.api.routes import auth, background, orders, products, support, users

api_router = APIRouter()

api_router.include_router(users.router)
api_router.include_router(orders.router)
api_router.include_router(products.router)
api_router.include_router(auth.router)
api_router.include_router(support.router)
api_router.include_router(background.router)