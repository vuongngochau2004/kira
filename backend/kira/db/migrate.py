"""Apply Alembic migrations at startup."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Connection

from kira.db.session import engine

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def _alembic_config(connection: Connection) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.attributes["connection"] = connection
    config.attributes["configure_logger"] = False
    return config


def _upgrade(connection: Connection) -> None:
    command.upgrade(_alembic_config(connection), "head")


async def run_migrations() -> None:
    async with engine.begin() as connection:
        await connection.run_sync(_upgrade)
