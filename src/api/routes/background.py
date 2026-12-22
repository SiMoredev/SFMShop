# Файл src/api/routes/background.py
import time

from fastapi import APIRouter, BackgroundTasks


router = APIRouter(tags=["background"])


def send_confirmation_email(order_id: int, email: str):
    time.sleep(5)
    return {order_id, email}


@router.post("/orders/{order_id}/confirm")
async def confirm_order(order_id: int, background_tasks: BackgroundTasks):
    email = str("trtre")
    background_tasks.add_task(send_confirmation_email, order_id, email)
    return True