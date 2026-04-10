"""
Repository for the WhatsAppSession domain model.
"""
from typing import List, Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.whatsapp_session import WhatsAppSession
from app.repositories.base import BaseRepository


class WhatsAppSessionRepository(BaseRepository[WhatsAppSession]):
    """Async repository for WhatsAppSession records."""

    def __init__(self, db: AsyncSession) -> None:
        super().__init__(WhatsAppSession, db)

    async def get_by_company(self, company_id: UUID) -> Optional[WhatsAppSession]:
        """Return the most recent session for a company."""
        result = await self.db.execute(
            select(WhatsAppSession)
            .where(WhatsAppSession.company_id == company_id)
            .order_by(WhatsAppSession.created_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def get_by_session_name(self, session_name: str) -> Optional[WhatsAppSession]:
        """Look up a session by its unique WAHA session name."""
        result = await self.db.execute(
            select(WhatsAppSession).where(
                WhatsAppSession.session_name == session_name
            )
        )
        return result.scalar_one_or_none()

    async def get_all_by_company(self, company_id: UUID) -> List[WhatsAppSession]:
        """Return all sessions for a company (latest first)."""
        result = await self.db.execute(
            select(WhatsAppSession)
            .where(WhatsAppSession.company_id == company_id)
            .order_by(WhatsAppSession.created_at.desc())
        )
        return list(result.scalars().all())
