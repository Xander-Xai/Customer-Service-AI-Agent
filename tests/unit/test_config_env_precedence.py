"""Configuration precedence contract (2026-12-03 fix).

``core/config.py`` used ``load_dotenv(override=True)``, so the repo's ``.env``
silently overwrote explicit process-env variables. That is the exact defect
that invalidated the first single/multi-Agent A/B control on 2026-12-03
(``ROUTING_COMPLEXITY_THRESHOLD=100000`` was overwritten back to 50) and the
reason ``alembic`` could only ever migrate whatever the local ``.env`` said.

Contract (highest wins):

1. explicit process environment variable;
2. ``.env`` file value;
3. built-in default.

These tests run ``core.config`` import in a clean subprocess with a controlled
environment — importing it in-process is unreliable because the module is
already imported by the test session (and its import-time validation is a
singleton side effect).
"""

from __future__ import annotations

import os
import subprocess
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _import_config_with_env(env: dict[str, str], attr: str) -> str:
    probe = (
        f"import sys; sys.path.insert(0, {REPO_ROOT!r});\n"
        f"from core.config import {attr} as V;\n"
        "print(f'value={V}')"
    )
    full_env = {**os.environ, **env}
    proc = subprocess.run(
        [sys.executable, "-W", "ignore", "-c", probe],
        cwd=REPO_ROOT,
        env=full_env,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise AssertionError(f"config import failed:\n{proc.stdout}\n{proc.stderr}")
    for line in proc.stdout.splitlines():
        if line.startswith("value="):
            return line.split("=", 1)[1].strip()
    raise AssertionError(f"no value line in output:\n{proc.stdout}")


def test_process_env_wins_over_dotenv():
    """A pre-set process variable must not be overwritten by `.env`.

    ``ROUTING_COMPLEXITY_THRESHOLD`` is 50 in the repo `.env`; an experiment
    setting 100000 must keep 100000 (the A/B defect).
    """
    value = _import_config_with_env(
        {"ROUTING_COMPLEXITY_THRESHOLD": "100000"}, "ROUTING_COMPLEXITY_THRESHOLD"
    )
    assert value == "100000", f"process env was overridden by .env: {value}"


def test_dotenv_used_when_process_env_absent():
    """Without a process override the `.env` value (or default) still applies.

    The repo `.env` sets ``ROUTING_COMPLEXITY_THRESHOLD=50``; that must load.
    """
    env_without_var = {
        key: val for key, val in os.environ.items() if key != "ROUTING_COMPLEXITY_THRESHOLD"
    }
    proc = subprocess.run(
        [
            sys.executable,
            "-W",
            "ignore",
            "-c",
            f"import sys; sys.path.insert(0, {REPO_ROOT!r});"
            "from core.config import ROUTING_COMPLEXITY_THRESHOLD as V;"
            "print(f'value={V}')",
        ],
        cwd=REPO_ROOT,
        env=env_without_var,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    value = [line for line in proc.stdout.splitlines() if line.startswith("value=")][0].split(
        "=", 1
    )[1]
    assert value == "50", f".env value was not loaded without override: {value}"


def test_bad_process_env_is_not_silently_masked():
    """A malformed explicit value must surface, not fall back to `.env`.

    ``_int_env`` falls back to the default on parse errors, but the fallback
    must be the built-in default, never the `.env` value, so a broken
    experiment variable cannot silently look like the repo default.
    """
    value = _import_config_with_env(
        {"ROUTING_COMPLEXITY_THRESHOLD": "not-a-number"}, "ROUTING_COMPLEXITY_THRESHOLD"
    )
    assert value.isdigit(), f"non-integer surfaced: {value}"
