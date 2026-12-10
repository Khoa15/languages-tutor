"""Run Alembic migrations with the owner role (the app role does not own tables)."""

from pathlib import Path

from alembic import command
from alembic.config import Config

from tutor.config import get_settings
from tutor.db import to_sqlalchemy_url

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def alembic_config(url: str | None = None) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    cfg.set_main_option(
        "sqlalchemy.url",
        to_sqlalchemy_url(url or get_settings().migration_database_url).replace("%", "%%"),
    )
    return cfg


def upgrade(url: str | None = None) -> None:
    command.upgrade(alembic_config(url), "head")
    setup_checkpointer(url)


def setup_checkpointer(url: str | None = None) -> None:
    """Create LangGraph checkpointer tables as the owner role (app role gets DML via default privileges)."""
    from langgraph.checkpoint.postgres import PostgresSaver

    with PostgresSaver.from_conn_string(url or get_settings().migration_database_url) as saver:
        saver.setup()


if __name__ == "__main__":
    upgrade()
