"""Read-only access to the legacy Go database (SQLite or PostgreSQL)."""

from __future__ import annotations

import os
import sqlite3
import urllib.parse
from contextlib import contextmanager
from typing import Any, Iterator


class SourceError(Exception):
    """The legacy source database could not be opened or read."""


def _sqlite_path(url: str) -> str:
    if url.startswith("sqlite+aiosqlite://"):
        url = "sqlite://" + url[len("sqlite+aiosqlite://") :]
    if url.startswith("sqlite:///"):
        return url[len("sqlite:///") :]
    if url.startswith("sqlite://"):
        return url[len("sqlite://") :]
    return url


class SourceDatabase:
    def __init__(self, connection, dialect: str, *, quote: str = '"'):
        self.connection = connection
        self.dialect = dialect
        self._quote = quote

    def _q(self, identifier: str) -> str:
        return self._quote + identifier.replace(self._quote, self._quote * 2) + self._quote

    def has_table(self, table: str) -> bool:
        try:
            if self.dialect == "sqlite":
                row = self.connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ? LIMIT 1",
                    (table,),
                ).fetchone()
                return row is not None
            row = self.connection.execute(
                "SELECT 1 FROM information_schema.tables "
                "WHERE table_schema = ANY(current_schemas(false)) AND table_name = %s LIMIT 1",
                (table,),
            ).fetchone()
            return row is not None
        except Exception as exc:
            raise SourceError("Could not inspect source database schema.") from exc

    def columns(self, table: str) -> set[str]:
        try:
            if self.dialect == "sqlite":
                rows = self.connection.execute(
                    f"PRAGMA table_info({self._q(table)})"
                ).fetchall()
                return {row["name"] for row in rows}
            rows = self.connection.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = ANY(current_schemas(false)) AND table_name = %s",
                (table,),
            ).fetchall()
            return {row["column_name"] for row in rows}
        except Exception as exc:
            raise SourceError("Could not inspect source database schema.") from exc

    def fetch_all(self, table: str) -> list[dict[str, Any]]:
        try:
            rows = self.connection.execute(f"SELECT * FROM {self._q(table)}").fetchall()
        except Exception as exc:
            raise SourceError("Could not read source table data.") from exc
        return [dict(row) for row in rows]

    def count(self, table: str) -> int:
        try:
            row = self.connection.execute(
                f"SELECT COUNT(*) AS count FROM {self._q(table)}"
            ).fetchone()
        except Exception as exc:
            raise SourceError("Could not count source table rows.") from exc
        if row is None:
            return 0
        if isinstance(row, dict):
            return int(row.get("count", 0))
        return int(row[0])

    def count_if_exists(self, table: str) -> int:
        if not self.has_table(table):
            return 0
        return self.count(table)

    def close(self) -> None:
        try:
            self.connection.rollback()
        except Exception:
            pass
        try:
            self.connection.close()
        except Exception:
            pass


@contextmanager
def open_source(url: str) -> Iterator[SourceDatabase]:
    if not url or not str(url).strip():
        raise SourceError("SOURCE_DATABASE_URL is not set.")
    raw = str(url).strip()
    lower = raw.lower()
    if lower.startswith(("sqlite://", "sqlite+aiosqlite://")) or "://" not in raw:
        path = _sqlite_path(raw)
        if not path:
            raise SourceError("SQLite source path is empty.")
        try:
            if path == ":memory:":
                connection = sqlite3.connect(":memory:")
            else:
                absolute = os.path.abspath(path)
                if not os.path.exists(absolute):
                    raise SourceError("Source database file does not exist.")
                quoted = urllib.parse.quote(absolute, safe="/")
                connection = sqlite3.connect(
                    f"file:{quoted}?mode=ro", uri=True
                )
            connection.row_factory = sqlite3.Row
            connection.isolation_level = None
            connection.execute("PRAGMA query_only = ON")
            connection.execute("BEGIN")
            source = SourceDatabase(connection, "sqlite")
        except SourceError:
            raise
        except Exception:
            raise SourceError("Could not open SQLite source database.") from None
        try:
            yield source
        finally:
            source.close()
        return

    if lower.startswith(("postgres://", "postgresql://", "postgresql+psycopg://")):
        try:
            import psycopg
            from psycopg.rows import dict_row
        except Exception:
            raise SourceError("PostgreSQL source support is unavailable.") from None
        dsn = raw.replace("postgresql+psycopg://", "postgresql://", 1)
        dsn = dsn.replace("postgres://", "postgresql://", 1)
        connection = None
        try:
            connection = psycopg.connect(dsn, row_factory=dict_row)
            connection.read_only = True
            connection.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
            source = SourceDatabase(connection, "postgresql")
        except Exception:
            if connection is not None:
                try:
                    connection.close()
                except Exception:
                    pass
            raise SourceError("Could not open PostgreSQL source database.") from None
        try:
            yield source
        finally:
            source.close()
        return

    raise SourceError("Unsupported source database URL.")
