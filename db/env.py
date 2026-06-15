"""Alembic environment using the same async database URL as the application."""

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from backend.config import get_settings
from backend.db.base import Base
import backend.db.models  # noqa: F401

config = context.config

# Check if a custom connection is provided programmatically
external_connection = config.attributes.get("connection")

# Check if a custom URL is provided programmatically or via -x db_url=...
cmd_url = config.attributes.get("sqlalchemy_url")
if not cmd_url:
    try:
        x_args = context.get_x_argument(as_dictionary=True)
        cmd_url = x_args.get("db_url")
    except Exception:
        cmd_url = None

if cmd_url:
    config.set_main_option("sqlalchemy.url", cmd_url)
else:
    config.set_main_option("sqlalchemy.url", get_settings().DATABASE_URL)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    if external_connection is not None:
        do_run_migrations(external_connection)
    else:
        import sys
        if sys.platform == "win32":
            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
