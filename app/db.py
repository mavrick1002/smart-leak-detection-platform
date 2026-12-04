"""Database engine, session and declarative Base (owner: Person B).

Contract with Person A (docs/INTEGRATION_A_B.md): keep the names
Base, engine, SessionLocal, session_scope(), init_db().
"""
from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import StaticPool

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./data/nrw.db")

_kwargs: dict = {"future": True}
if DATABASE_URL.startswith("sqlite"):
    _kwargs["connect_args"] = {"check_same_thread": False}
    if ":memory:" in DATABASE_URL:
        _kwargs["poolclass"] = StaticPool  # one shared in-memory DB (tests)
    else:
        Path(DATABASE_URL.replace("sqlite:///", "", 1)).parent.mkdir(parents=True, exist_ok=True)

engine = create_engine(DATABASE_URL, **_kwargs)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, future=True)


class Base(DeclarativeBase):
    pass


@contextmanager
def session_scope():
    """Transactional scope: commit on success, rollback on error."""
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_db():
    """FastAPI dependency (case endpoints commit explicitly)."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Create every table: Person A's ingest/intelligence tables and Person B's case/audit tables."""
    import app.cases.models  # noqa: F401  (cases, audit_log)
    import app.models  # noqa: F401  (dma, dma_metric, citizen_report, ...)
    Base.metadata.create_all(bind=engine)
