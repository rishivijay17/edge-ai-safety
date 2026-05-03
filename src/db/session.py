"""Async SQLAlchemy session manager."""
from __future__ import annotations

import os

from dotenv import load_dotenv
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.db.models import Base

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./incidents.db")

engine = create_async_engine(DATABASE_URL, echo=False)
async_session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def init_db(clear_on_startup: bool = True):
    """Initialize database, optionally clearing all incidents on startup."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    if clear_on_startup:
        async with async_session_maker() as session:
            from sqlalchemy import delete
            from src.db.models import Incident
            await session.execute(delete(Incident))
            await session.commit()
            print("[DB] Cleared all incidents for fresh session")
