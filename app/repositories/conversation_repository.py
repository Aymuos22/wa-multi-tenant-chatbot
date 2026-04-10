"""
Repository for the Conversation model.
"""
import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.conversation import Conversation
from app.repositories.base import BaseRepository


class ConversationRepository(BaseRepository[Conversation]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(Conversation, db)

    async def get_by_company_and_phone(
        self, company_id: uuid.UUID, customer_phone: str
    ) -> Optional[Conversation]:
        """
        Retrieve an active conversation for a (company, phone) pair.

        Returns the most recent active conversation or None.
        """
        result = await self.db.execute(
            select(Conversation)
            .where(
                Conversation.company_id == company_id,
                Conversation.customer_phone == customer_phone,
                Conversation.status == "active",
            )
            .order_by(Conversation.created_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def touch_last_message_at(
        self, conversation_id: uuid.UUID, ts: datetime
    ) -> None:
        """Update ``last_message_at`` without needing an ORM-loaded object."""
        await self.db.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(last_message_at=ts)
        )
        await self.db.flush()
