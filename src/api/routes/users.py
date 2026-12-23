from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from starlette import status

from src.api.limiter import limiter
from src.core.config import settings
from src.core.constants import POSTGRES_INT32_MAX
from src.core.exceptions import NotUniqueEmailError
from src.dependencies import get_user_service
from src.schemas.user import UserCreate, UserResponse
from src.services.user_service import UserService

router = APIRouter(prefix="/users", tags=["users"])

@router.post("/", response_model=UserResponse)
async def create_user(
    user_data: UserCreate, service: Annotated[UserService, Depends(get_user_service)]):
    try:
        user = await service.create_user(
            name=user_data.name,
            email=user_data.email,
            password=user_data.password
        )
    except NotUniqueEmailError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return user


@router.get("/{user_id}", response_model=UserResponse)
@limiter.limit(settings.rate_limit_read)
async def get_user(
    request: Request,
    response: Response,
    user_id: Annotated[int, Path(ge=1, le=POSTGRES_INT32_MAX)],
    service: Annotated[UserService, Depends(get_user_service)],
):
    try:
        user = await service.user_repo.get_by_id(user_id)
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Пользователь с id={user_id} не найден",
            )
        return user

    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))