"""Regression guards for L3-05: CI real-DB gates, SLA alert assertion, and SQLite 003 migration."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine, inspect

from alembic import command
from alembic.config import Config

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_ci_runtime_e2e_wires_fresh_db_and_checkpoint_gates() -> None:
    ci_text = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "TEST_FRESH_DB_ADMIN_URL:" in ci_text
    assert "TEST_POSTGRES_CHECKPOINT_URL:" in ci_text
    assert "tests/integration/test_fresh_db_migration.py" in ci_text
    assert "tests/integration/test_checkpoint_postgres.py" in ci_text


def test_sla_violation_alert_e2e_does_not_xfail() -> None:
    content = (REPO_ROOT / "tests" / "e2e" / "test_all.py").read_text(encoding="utf-8")
    assert "pytest.xfail(" not in content


def test_sqlite_alembic_upgrade_from_base_to_head(tmp_path: Path, monkeypatch) -> None:
    db_file = tmp_path / "l3_05_migrate.db"
    db_url = f"sqlite:///{db_file}"
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", db_url)
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.chdir(REPO_ROOT)
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    engine = create_engine(db_url)
    try:
        tables = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()
    assert {"users", "agent_runs", "tool_side_effects", "human_approvals"}.issubset(tables)
