"""SQLAlchemy engine, session, transaction, and readiness primitives."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from packages.config import PersistenceSettings

SessionFactory = sessionmaker[Session]


@dataclass(frozen=True, slots=True)
class DatabaseHealth:
    """One safe database readiness snapshot."""

    reachable: bool
    detail: str | None = None

    @property
    def healthy(self) -> bool:
        """Report whether the database accepted a validation query."""

        return self.reachable


def create_database_engine(settings: PersistenceSettings) -> Engine:
    """Build a lazy PostgreSQL engine without opening a connection."""

    return create_engine(
        str(settings.database_url),
        echo=settings.database_echo,
        pool_pre_ping=True,
        pool_size=settings.database_pool_size,
        pool_timeout=settings.database_pool_timeout_seconds,
    )


def create_session_factory(engine: Engine) -> SessionFactory:
    """Create the injectable session factory used by repositories."""

    return sessionmaker(bind=engine, expire_on_commit=False)


@contextmanager
def session_scope(session_factory: SessionFactory) -> Iterator[Session]:
    """Commit one unit of work, rolling it back completely on failure."""

    session = session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def check_database_health(engine: Engine) -> DatabaseHealth:
    """Probe the database without returning driver details or credentials."""

    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1")).scalar_one()
    except SQLAlchemyError as error:
        return DatabaseHealth(
            reachable=False,
            detail=f"Database readiness check failed ({type(error).__name__})",
        )
    return DatabaseHealth(reachable=True)
