"""Database engine, foreign-key enforcement, write guard, and transaction helpers."""

from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from app.models import Base, SchemaMeta, SystemState, utc_now_iso

SCHEMA_VERSION = "1"


def create_db_engine(database_url: str) -> Engine:
    """Create a SQLite engine enforcing foreign keys and safe WAL concurrency."""
    connect_args = {"check_same_thread": False, "timeout": 10} if database_url.startswith("sqlite") else {}
    engine = create_engine(database_url, connect_args=connect_args, future=True)

    if database_url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
            try:
                cursor.execute("PRAGMA journal_mode=WAL")
            except Exception:
                pass
            cursor.close()

    return engine


class Database:
    """Encapsulates engine, session factory, and single application write guard."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        self.engine = create_db_engine(database_url)
        self.SessionLocal = sessionmaker(bind=self.engine, autoflush=False, autocommit=False, expire_on_commit=False)
        self.write_guard = threading.RLock()

    def init_schema(self) -> None:
        with self.write_guard:
            Base.metadata.create_all(self.engine)
            with self.SessionLocal() as session:
                meta = session.get(SchemaMeta, "schema_version")
                if meta is None:
                    session.add(SchemaMeta(key="schema_version", value=SCHEMA_VERSION, updated_at=utc_now_iso()))
                sys_state = session.get(SystemState, 1)
                if sys_state is None:
                    session.add(
                        SystemState(
                            id=1,
                            stopped=False,
                            epoch=1,
                            operator_id=None,
                            reason="Initialized",
                            changed_at=utc_now_iso(),
                        )
                    )
                session.commit()

    def check_ready(self) -> dict[str, object]:
        with self.SessionLocal() as session:
            fk_row = session.execute(text("PRAGMA foreign_keys")).scalar()
            meta = session.get(SchemaMeta, "schema_version")
            return {
                "ready": True,
                "foreign_keys": bool(fk_row),
                "schema_version": meta.value if meta else None,
            }

    @contextmanager
    def read_session(self) -> Iterator[Session]:
        session = self.SessionLocal()
        try:
            yield session
        finally:
            session.close()

    @contextmanager
    def write_tx(self) -> Iterator[Session]:
        """Short guarded atomic write transaction. Never await I/O inside this block."""
        with self.write_guard:
            session = self.SessionLocal()
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()

    def dispose(self) -> None:
        self.engine.dispose()
