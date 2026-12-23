from decimal import Decimal

from pydantic import AliasChoices, BaseModel, Field


class OrderCreate(BaseModel):
    product_id: int = Field(..., gt=0)
    quantity: int = Field(..., gt=0)


class LegacyOrderCreate(OrderCreate):
    user_id: int = Field(gt=0)
    quantity: int = Field(gt=0, validation_alias=AliasChoices("quantity", "stock"))


class OrderItemResponse(BaseModel):
    product_id: int
    quantity: int
    price: Decimal

    model_config = {"from_attributes": True}


class OrderResponse(BaseModel):
    id: int
    user_id: int
    total: Decimal
    status: str
    items: list[OrderItemResponse] = Field(validation_alias="order_items")

    model_config = {"from_attributes": True}