from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from src.database.models import OutboxEvent
from src.schemas.outbox import OutboxCreate

class OutboxRepository:
    """Репозиторий для работы с брокером"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(self, event: OutboxCreate) -> OutboxEvent:
        row = OutboxEvent(**event.model_dump())
        self.session.add(row)
        await self.session.flush()
        return row