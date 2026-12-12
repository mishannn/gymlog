"""Seed the full exercise catalog.

Usage: ``cd backend && uv run python scripts/seed.py``.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from app.db import get_session_factory
from app.services.catalog_seed import seed_dataset


async def main(path: str | None = None) -> None:
    catalog_path = Path(path) if path else Path(__file__).resolve().parents[1] / "app" / "data" / "exercises.json"
    dataset = json.loads(catalog_path.read_text())
    if not isinstance(dataset, list) or len(dataset) < 1000:
        raise SystemExit(f"Unexpected catalog: {catalog_path}")
    factory = get_session_factory()
    async with factory() as session:
        stats = await seed_dataset(session, dataset)
        await session.commit()
    print(
        f"Seeded {stats['exercises']} exercises, {stats['aliases']} aliases, "
        f"{stats['secondary']} secondary groups in {stats['chunks']} batches."
    )


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else None))
