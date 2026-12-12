from __future__ import annotations

from collections.abc import AsyncIterator

from sqlalchemy import event
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from .config import get_settings


class Base(DeclarativeBase):
    pass


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None
_session_factory_engine: AsyncEngine | None = None
_engine_url: str | None = None


def _connect_args(url: str) -> dict:
    if url.startswith("postgresql"):
        if "-pooler" in url or "pooler" in url:
            # PgBouncer in transaction mode cannot rely on prepared statements.
            return {"prepare_threshold": None}
        return {}
    return {}


def _make_engine(url: str) -> AsyncEngine:
    options: dict = {"connect_args": _connect_args(url)}
    if url.startswith("postgresql"):
        # A pre-ping costs one extra round trip on every request; Neon's pooler
        # and pool_recycle keep connections healthy without it.
        options.update(
            pool_pre_ping=False,
            pool_recycle=240,
            pool_size=5,
            max_overflow=5,
            pool_use_lifo=True,
        )
    engine = create_async_engine(url, **options)
    if url.startswith("sqlite"):
        @event.listens_for(engine.sync_engine, "connect")
        def _sqlite_foreign_keys(dbapi_connection, _record):  # pragma: no cover - driver hook
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()
    return engine


def get_engine() -> AsyncEngine:
    global _engine, _engine_url
    settings = get_settings()
    url = settings.async_database_url
    if _engine is None or _engine_url != url:
        _engine = _make_engine(url)
        _engine_url = url
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory, _session_factory_engine
    engine = get_engine()
    if _session_factory is None or _session_factory_engine is not engine:
        _session_factory = async_sessionmaker(engine, expire_on_commit=False)
        _session_factory_engine = engine
    return _session_factory


async def dispose_engine() -> None:
    global _engine, _session_factory, _session_factory_engine, _engine_url
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None
    _session_factory_engine = None
    _engine_url = None


async def get_session() -> AsyncIterator[AsyncSession]:
    factory = get_session_factory()
    async with factory() as session:
        yield session
