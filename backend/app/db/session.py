"""Engine, sessions and Alembic upgrade for the workbench database."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import BACKEND_DIR, Settings

logger = logging.getLogger(__name__)


class Database:
    """Owns the engine and session factory for one app instance."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.engine: Engine = create_engine(settings.database_url, pool_pre_ping=True, pool_size=5, max_overflow=10)
        self.sessions = sessionmaker(self.engine, expire_on_commit=False)

    @contextmanager
    def session(self) -> Iterator[Session]:
        """Session that commits on success and rolls back on error."""
        db = self.sessions()
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def upgrade(self) -> None:
        """Apply Alembic migrations up to ``head`` (creates the schemas and tables)."""
        from alembic import command
        from alembic.config import Config

        cfg = Config(str(BACKEND_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(Path(BACKEND_DIR) / "migrations"))
        cfg.attributes["connection_url"] = self.settings.database_url
        command.upgrade(cfg, "head")
        logger.info("database schema is up to date")

    def dispose(self) -> None:
        self.engine.dispose()
