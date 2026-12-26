from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings


class Base(DeclarativeBase):
    pass


_settings = get_settings()
_connect_args = {"check_same_thread": False} if _settings.is_sqlite_app_db else {}
engine = create_engine(_settings.database_url, connect_args=_connect_args, future=True)

if _settings.is_sqlite_app_db:

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_connection, _record):  # pragma: no cover - driver hook
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


# Additive migrations for installs created before a column existed. create_all() only
# creates missing tables, so new nullable/defaulted columns need an explicit ALTER.
_ADDITIVE_COLUMNS: dict[str, dict[str, str]] = {
    "column_metadata": {"has_default": "BOOLEAN NOT NULL DEFAULT 0"},
}


def _apply_additive_migrations() -> None:
    if not _settings.is_sqlite_app_db:
        return
    with engine.begin() as connection:
        for table, columns in _ADDITIVE_COLUMNS.items():
            existing = {
                row[1] for row in connection.exec_driver_sql(f'PRAGMA table_info("{table}")').fetchall()
            }
            if not existing:
                continue
            for name, ddl in columns.items():
                if name not in existing:
                    connection.exec_driver_sql(f'ALTER TABLE "{table}" ADD COLUMN "{name}" {ddl}')


def init_db() -> None:
    from . import models  # noqa: F401  (register mappers)

    Base.metadata.create_all(bind=engine)
    _apply_additive_migrations()
