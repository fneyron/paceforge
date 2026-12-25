from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import settings

engine = create_async_engine(
    settings.DATABASE_URL,
    echo=settings.DEBUG,
    hide_parameters=not settings.DEBUG,  # an error's text goes to the logs and the tracker: never an athlete's values
    pool_pre_ping=True,
    pool_size=settings.DB_POOL_SIZE,  # the connection budget: app.config
    max_overflow=settings.DB_MAX_OVERFLOW,
)

async_session_factory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


@asynccontextmanager
async def get_task_session() -> AsyncGenerator[AsyncSession, None]:
    """Create a fresh engine+session for Celery tasks (new event loop safe)."""
    task_engine = create_async_engine(
        settings.DATABASE_URL,
        echo=False,
        hide_parameters=True,
        pool_pre_ping=True,
        pool_size=settings.DB_TASK_POOL_SIZE,
        max_overflow=settings.DB_TASK_MAX_OVERFLOW,
    )
    factory = async_sessionmaker(
        task_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    async with factory() as session:
        try:
            yield session
        finally:
            await task_engine.dispose()
