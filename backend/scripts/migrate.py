"""Run Alembic migrations.

Usage: ``cd backend && uv run python scripts/migrate.py``.

The same thing can be done with ``uv run alembic upgrade head``; this wrapper
keeps the command in the project's documented workflow.
"""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config

from alembic import command


def main() -> None:
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    command.upgrade(config, "head")


if __name__ == "__main__":
    main()
