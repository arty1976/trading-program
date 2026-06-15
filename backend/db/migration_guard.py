"""
Migration Guard
Provides runtime verification that the database schema matches the Alembic HEAD.
Fail-closed startup guard.
"""

import os
from pathlib import Path
from typing import Any
from sqlalchemy.ext.asyncio import AsyncEngine
from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.runtime.migration import MigrationContext

from backend.logging_utils import get_logger

logger = get_logger(__name__)


def check_db_revision_sync(connection: Any) -> None:
    """Synchronous revision check executed via run_sync."""
    # Resolve project root and alembic.ini path
    project_root = Path(__file__).resolve().parents[2]
    ini_path = project_root / "db" / "alembic.ini"

    if not ini_path.is_file():
         raise RuntimeError(f"Alembic configuration file not found at: {ini_path}")

    config = Config(str(ini_path))
    # Make script location absolute to prevent path resolution failures
    script_loc = project_root / "db"
    config.set_main_option("script_location", str(script_loc))

    script = ScriptDirectory.from_config(config)
    context = MigrationContext.configure(connection)

    db_heads = set(context.get_current_heads())
    script_heads = set(script.get_heads())

    logger.info(f"Database migration check: db_heads={list(db_heads)}, script_heads={list(script_heads)}")

    # 1. Check for multiple heads in DB or scripts
    if len(db_heads) > 1 or len(script_heads) > 1:
        msg = f"Multiple heads detected (DB: {list(db_heads)}, Alembic: {list(script_heads)}). Startup blocked."
        logger.critical(msg)
        raise RuntimeError(msg)

    # 2. Check if the database has not been stamped/migrated at all (unstamped)
    if not db_heads and script_heads:
        msg = f"Database is unstamped/empty (DB heads: empty, Alembic heads: {list(script_heads)}). Startup blocked."
        logger.critical(msg)
        raise RuntimeError(msg)

    # 3. Check for mismatches
    if db_heads != script_heads:
        # Check if any db_head is unknown in the script directory
        for db_head in db_heads:
            try:
                script.get_revision(db_head)
            except Exception as e:
                msg = f"Unknown database revision '{db_head}' detected. Startup blocked."
                logger.critical(msg)
                raise RuntimeError(msg) from e

        msg = f"Database revision mismatch: DB heads {list(db_heads)}, but Alembic heads are {list(script_heads)}."
        logger.critical(msg)
        raise RuntimeError(msg)


async def verify_database_revision(engine: AsyncEngine) -> None:
    """
    Asynchronously queries the database revision and validates it against Alembic HEAD.
    """
    try:
        async with engine.connect() as conn:
            await conn.run_sync(check_db_revision_sync)
    except Exception as e:
        logger.critical(f"Database revision verification failed: {e}")
        raise RuntimeError(f"Database revision verification failed: {e}") from e
