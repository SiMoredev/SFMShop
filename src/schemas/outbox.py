from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class OutboxCreate(BaseModel):

    event_type: str = Field(..., min_length=1, max_length=100)
    payload: dict[str, Any]


class OutboxResponse(BaseModel):

    id: int
    event_type: str
    payload: dict[str, Any]
    created_at: datetime
    published_at: datetime | None

    model_config = {"from_attributes": True}