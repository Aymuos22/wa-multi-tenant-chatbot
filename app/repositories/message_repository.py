"""
Repository for the Message model.
"""
import uuid
from typing import List, Optional

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.message import Message
from app.repositories.base import BaseRepository


class MessageRepository(BaseRepository[Message]):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(Message, db)

    async def list_by_conversation(
        self, conversation_id: uuid.UUID, limit: int = 50
    ) -> List[Message]:
        """Return up to *limit* messages oldest-first (legacy ordering)."""
        result = await self.db.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def list_recent_for_conversation(
        self, conversation_id: uuid.UUID, limit: int = 30
    ) -> List[Message]:
        """Return the *limit* most recent messages in chronological order."""
        result = await self.db.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(desc(Message.created_at))
            .limit(limit)
        )
        rows = list(result.scalars().all())
        return list(reversed(rows))

    async def get_by_waha_id(self, waha_message_id: str) -> Optional[Message]:
        """Find a message by its external WAHA ID (for deduplication)."""
        result = await self.db.execute(
            select(Message).where(Message.waha_message_id == waha_message_id)
        )
        return result.scalar_one_or_none()
