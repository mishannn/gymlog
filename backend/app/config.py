from __future__ import annotations

import os
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration.

    FastAPI Cloud sets ``FASTAPI_PUBLIC_URL``; ``BETTER_AUTH_URL`` remains the
    explicit public origin used for OAuth resource identifiers and links.
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "sqlite+aiosqlite:///./gymlog.db"
    better_auth_url: str | None = None
    app_origin: str = "http://localhost:5173"
    app_home_url: str | None = None
    better_auth_secret: str = "dev-only-change-me-at-least-32-characters"
    admin_bootstrap_token: str = ""

    session_ttl_seconds: int = 60 * 60 * 24 * 7
    session_update_age_seconds: int = 60 * 60 * 24
    access_token_ttl_seconds: int = 60 * 60
    refresh_token_ttl_seconds: int = 30 * 24 * 60 * 60
    max_sync_payload_bytes: int = 8 * 1024 * 1024

    @property
    def base_url(self) -> str:
        value = (
            self.better_auth_url
            or os.getenv("FASTAPI_PUBLIC_URL")
            or "http://localhost:8000"
        )
        return value.rstrip("/")

    @property
    def mcp_resource(self) -> str:
        return f"{self.base_url}/mcp"

    @property
    def api_resource(self) -> str:
        return f"{self.base_url}/api"

    @property
    def secure_cookies(self) -> bool:
        return self.base_url.startswith("https://")

    @property
    def app_home(self) -> str | None:
        configured = (self.app_home_url or "").strip()
        if configured:
            return configured
        origin = (self.app_origin or "").strip()
        return origin or None

    @property
    def async_database_url(self) -> str:
        return normalize_async_url(self.database_url)

    @property
    def sync_database_url(self) -> str:
        return normalize_sync_url(self.database_url)


def normalize_async_url(url: str) -> str:
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    if url.startswith("sqlite://") and "+aiosqlite" not in url:
        return "sqlite+aiosqlite://" + url[len("sqlite://") :]
    return url


def normalize_sync_url(url: str) -> str:
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://") :]
    if url.startswith("postgresql+psycopg://"):
        return "postgresql://" + url[len("postgresql+psycopg://") :]
    if url.startswith("postgresql+asyncpg://"):
        return "postgresql://" + url[len("postgresql+asyncpg://") :]
    if url.startswith("sqlite+aiosqlite://"):
        return "sqlite://" + url[len("sqlite+aiosqlite://") :]
    return url


@lru_cache
def get_settings() -> Settings:
    return Settings()
