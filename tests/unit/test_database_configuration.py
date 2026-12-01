from __future__ import annotations

import pytest
from sqlalchemy.pool import StaticPool


def test_empty_url_selects_sqlite_only_in_development(tmp_path):
    from db.database_config import resolve_database_url

    url, kind = resolve_database_url("", dev_mode=True, db_path=str(tmp_path / "local.db"))

    assert url == f"sqlite:///{tmp_path / 'local.db'}"
    assert kind == "sqlite"


@pytest.mark.parametrize(
    "value",
    [
        "",
        "not-a-url",
        "mysql://user:secret@localhost/customer_service",
        "sqlite:///data/customer_service.db",
    ],
)
def test_production_rejects_missing_malformed_and_non_postgresql_urls(value, tmp_path):
    from db.database_config import DatabaseConfigurationError, resolve_database_url

    with pytest.raises(DatabaseConfigurationError):
        resolve_database_url(value, dev_mode=False, db_path=str(tmp_path / "must-not-exist.db"))

    assert not (tmp_path / "must-not-exist.db").exists()


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("postgres://user:secret@localhost:5432/customer_service", "postgresql://"),
        (
            "postgresql+psycopg://user:secret@localhost:5432/customer_service",
            "postgresql+psycopg://",
        ),
        (
            "postgresql+psycopg2://user:secret@localhost:5432/customer_service",
            "postgresql+psycopg2://",
        ),
    ],
)
def test_postgresql_urls_are_recognized_and_legacy_scheme_is_normalized(value, expected):
    from db.database_config import resolve_database_url

    resolved, kind = resolve_database_url(value, dev_mode=False, db_path="unused.db")

    assert resolved.startswith(expected)
    assert kind == "postgresql"


@pytest.mark.parametrize(
    "value",
    [
        "postgresql://user:secret@localhost:not-a-port/customer_service",
        "postgresql:///",
        "postgresql+asyncpg://user:secret@localhost/customer_service",
    ],
)
def test_production_rejects_invalid_postgresql_url_or_unsupported_driver(value):
    from db.database_config import DatabaseConfigurationError, resolve_database_url

    with pytest.raises(DatabaseConfigurationError):
        resolve_database_url(value, dev_mode=False, db_path="unused.db")


def test_postgresql_engine_options_are_bounded_and_have_connect_timeout():
    from db.database_config import database_engine_options

    options = database_engine_options(
        "postgresql",
        pool_size=4,
        max_overflow=2,
        pool_timeout=5,
        pool_recycle=1800,
        connect_timeout=5,
    )

    assert options["pool_size"] == 4
    assert options["max_overflow"] == 2
    assert options["pool_timeout"] == 5
    assert options["pool_recycle"] == 1800
    assert options["connect_args"] == {"connect_timeout": 5}
    assert options["pool_pre_ping"] is True


def test_sqlite_engine_options_keep_single_connection_test_behavior():
    from db.database_config import database_engine_options

    options = database_engine_options(
        "sqlite",
        pool_size=4,
        max_overflow=2,
        pool_timeout=5,
        pool_recycle=1800,
        connect_timeout=5,
    )

    assert options["poolclass"] is StaticPool
    assert options["connect_args"] == {"check_same_thread": False}


@pytest.mark.parametrize(
    "overrides",
    [
        {"pool_size": 0},
        {"max_overflow": -1},
        {"pool_timeout": 0},
        {"pool_timeout": float("nan")},
        {"pool_recycle": 0},
        {"connect_timeout": 0},
    ],
)
def test_engine_options_reject_non_positive_limits(overrides):
    from db.database_config import DatabaseConfigurationError, database_engine_options

    settings = {
        "pool_size": 4,
        "max_overflow": 2,
        "pool_timeout": 5,
        "pool_recycle": 1800,
        "connect_timeout": 5,
    }
    settings.update(overrides)

    with pytest.raises(DatabaseConfigurationError):
        database_engine_options("postgresql", **settings)


def test_application_database_guard_accepts_only_valid_postgresql_in_production():
    from core.config import validate_app_database_dsn

    assert (
        validate_app_database_dsn(
            dev_mode=False,
            database_url="postgresql+psycopg://user:secret@localhost:5432/customer_service",
        )
        == []
    )
    assert validate_app_database_dsn(
        dev_mode=False,
        database_url="postgresql://user:secret@localhost:not-a-port/customer_service",
    )


@pytest.mark.parametrize(
    "settings",
    [
        (0, 2, 5, 1800, 5, 1, 3),
        (4, -1, 5, 1800, 5, 1, 3),
        (4, 2, 0, 1800, 5, 1, 3),
        (4, 2, 5, 0, 5, 1, 3),
        (4, 2, 5, 1800, 0, 1, 3),
        (4, 2, 5, 1800, 5, 4, 3),
        (4, 2, float("inf"), 1800, 5, 1, 3),
    ],
)
def test_database_pool_settings_guard_rejects_invalid_bounds(settings):
    from core.config import validate_database_pool_settings

    assert validate_database_pool_settings(*settings)


def test_database_pool_settings_guard_accepts_documented_budget():
    from core.config import validate_database_pool_settings

    assert validate_database_pool_settings(4, 2, 5, 1800, 5, 1, 3) == []


def test_production_database_init_rejects_missing_alembic_config_without_create_all(
    monkeypatch, tmp_path
):
    from unittest.mock import patch

    import core.config as config
    import db.database as database

    monkeypatch.setattr(config, "ALEMBIC_CONFIG_PATH", str(tmp_path / "missing-alembic.ini"))
    monkeypatch.setattr(database, "_DEV_MODE", False)

    with (
        patch.object(database.Base.metadata, "create_all") as create_all,
        pytest.raises(config.ConfigurationError, match="迁移"),
    ):
        database.init_db()

    create_all.assert_not_called()


def test_database_info_does_not_expose_credential_bearing_username_or_dsn(monkeypatch):
    import db.database as database

    monkeypatch.setattr(
        database,
        "DATABASE_URL",
        "postgresql+psycopg://customer:secret-password@db.example:5432/customer_service",
    )
    monkeypatch.setattr(database, "_DB_TYPE", "postgresql")
    monkeypatch.setattr(database, "_is_postgresql", True)

    info = database.get_database_info()

    assert "username" not in info
    assert "url" not in info
    assert "secret-password" not in repr(info)
