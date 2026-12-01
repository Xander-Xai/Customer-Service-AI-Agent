"""Strict database URL resolution and bounded SQLAlchemy engine options."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from sqlalchemy.engine import make_url
from sqlalchemy.pool import StaticPool


class DatabaseConfigurationError(ValueError):
    """A database URL or pool setting is missing, malformed, or unsupported."""


_POSTGRES_DRIVERS = {"", "psycopg", "psycopg2"}


def resolve_database_url(
    configured_url: str | None,
    *,
    dev_mode: bool,
    db_path: str,
) -> tuple[str, str]:
    """Return a normalized SQLAlchemy URL and database kind.

    Empty configuration may select a local SQLite file only in development.
    Production requires a valid PostgreSQL URL. Errors deliberately omit the
    supplied value because URLs may contain credentials.
    """
    raw = (configured_url or "").strip().strip("\"'")
    if not raw:
        if dev_mode:
            return f"sqlite:///{Path(db_path)}", "sqlite"
        raise DatabaseConfigurationError("Production requires an explicit PostgreSQL DATABASE_URL")

    try:
        url = make_url(raw)
        drivername = url.drivername.lower()
        dialect, separator, driver = drivername.partition("+")
        if dialect in {"postgres", "postgresql"}:
            if separator and driver not in _POSTGRES_DRIVERS:
                raise DatabaseConfigurationError(
                    "DATABASE_URL uses an unsupported PostgreSQL driver"
                )
            # Accessing port triggers SQLAlchemy's numeric/range validation.
            _ = url.port
            if not url.database:
                raise DatabaseConfigurationError("DATABASE_URL must name a PostgreSQL database")
            normalized_dialect = "postgresql" + (f"+{driver}" if separator else "")
            return url.set(drivername=normalized_dialect).render_as_string(hide_password=False), (
                "postgresql"
            )
        if dialect == "sqlite":
            if not dev_mode:
                raise DatabaseConfigurationError("Production DATABASE_URL must use PostgreSQL")
            return url.render_as_string(hide_password=False), "sqlite"
    except DatabaseConfigurationError:
        raise
    except Exception as exc:
        raise DatabaseConfigurationError("DATABASE_URL is not a valid SQLAlchemy URL") from exc

    raise DatabaseConfigurationError("DATABASE_URL uses an unsupported database dialect")


def database_engine_options(
    database_kind: str,
    *,
    pool_size: int,
    max_overflow: int,
    pool_timeout: float,
    pool_recycle: int,
    connect_timeout: int,
) -> dict[str, Any]:
    """Build validated SQLAlchemy engine options for the selected backend."""
    if database_kind not in {"postgresql", "sqlite"}:
        raise DatabaseConfigurationError("Unsupported database kind")
    if pool_size < 1:
        raise DatabaseConfigurationError("DATABASE_POOL_SIZE must be positive")
    if max_overflow < 0:
        raise DatabaseConfigurationError("DATABASE_MAX_OVERFLOW cannot be negative")
    if not math.isfinite(pool_timeout) or pool_timeout <= 0:
        raise DatabaseConfigurationError("DATABASE_POOL_TIMEOUT must be positive")
    if pool_recycle <= 0:
        raise DatabaseConfigurationError("DATABASE_POOL_RECYCLE must be positive")
    if connect_timeout <= 0:
        raise DatabaseConfigurationError("DATABASE_CONNECT_TIMEOUT must be positive")

    if database_kind == "sqlite":
        return {
            "connect_args": {"check_same_thread": False},
            "poolclass": StaticPool,
            "pool_pre_ping": True,
        }

    return {
        "pool_pre_ping": True,
        "pool_size": pool_size,
        "max_overflow": max_overflow,
        "pool_timeout": pool_timeout,
        "pool_recycle": pool_recycle,
        "connect_args": {"connect_timeout": connect_timeout},
    }
