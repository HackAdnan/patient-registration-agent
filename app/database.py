"""Engine and session management."""

from collections.abc import Iterator
from contextlib import contextmanager

from flask import Flask, current_app
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


def init_database(app: Flask) -> None:
    url = app.config["DATABASE_URL"]
    options: dict = {}
    if url.startswith("postgresql"):
        # Neon suspends idle databases and drops their connections, so check a
        # pooled connection before use and give up quickly if the DB is down:
        # a caller is waiting on the other end of the phone.
        options = {
            "pool_pre_ping": True,
            "pool_recycle": 280,
            # Neon's pooler hands each transaction a different connection, so
            # server-side prepared statements can't be relied on.
            "connect_args": {"connect_timeout": 8, "prepare_threshold": None},
        }
    engine = create_engine(url, **options)
    app.extensions["db_engine"] = engine
    app.extensions["db_sessionmaker"] = sessionmaker(engine, expire_on_commit=False)


def create_tables(app: Flask) -> None:
    from . import models  # noqa: F401  (registers the tables on Base)

    Base.metadata.create_all(app.extensions["db_engine"])


@contextmanager
def session_scope() -> Iterator[Session]:
    """One transaction: commit on success, roll back on any exception."""
    session = current_app.extensions["db_sessionmaker"]()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
