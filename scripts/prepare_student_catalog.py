"""Load a previously prepared catalog snapshot into PostgreSQL."""

import argparse
import asyncio
from pathlib import Path

from app.db.database import AsyncSessionLocal, engine
from app.services.prepared_catalog import CatalogSnapshot, save_prepared_catalog


async def load(path: Path):
    snapshot = CatalogSnapshot.model_validate_json(path.read_bytes())
    async with AsyncSessionLocal.begin() as db:
        await save_prepared_catalog(db, snapshot)
    await engine.dispose()
    print(f"Prepared {len(snapshot.candidates)} candidates")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--load", required=True, type=Path)
    asyncio.run(load(parser.parse_args().load))
