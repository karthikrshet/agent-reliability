"""
Database session dependency and connection engine for FastAPI server.
"""

from __future__ import annotations

import os
from collections.abc import AsyncGenerator
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Finished runs and the local database. Workers on other machines need to share this folder.
DATA_DIR = Path(os.getenv("ARL_DATA_DIR", ".arl"))


def get_default_database_url() -> str:
    """Return database URL from env or resolve to a local SQLite database in .arl/."""
    configured_url = os.getenv("DATABASE_URL")
    if configured_url:
        return configured_url
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    local_db_path = DATA_DIR / "arl_local.db"
    return f"sqlite+aiosqlite:///{local_db_path.resolve().as_posix()}"


DATABASE_URL = get_default_database_url()

# For SQLite, avoid unsupported pool arguments
connect_args = {"check_same_thread": False} if "sqlite" in DATABASE_URL else {}

engine = create_async_engine(
    DATABASE_URL,
    echo=False,
    future=True,
    connect_args=connect_args,
)

async_session_factory = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency providing an async database session per request."""
    async with async_session_factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
