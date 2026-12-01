"""Provider-credential loader — contract tests.

The loader is the only place in the repository that reads real provider
credentials. Its contract is narrow and security-relevant:

* real credentials live in a **git-ignored** file, never in the tracked
  default lane (``.env`` / ``.env.test``), because the offline lane must
  keep placeholder credentials (see
  ``tests/unit/test_offline_lane_contract.py``);
* an environment variable that is already set **always wins**;
* unknown variable names in the file are ignored, so a stray entry cannot
  shadow an unrelated environment variable;
* no helper ever returns or prints a credential **value** — only names and
  booleans.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from evaluation.agent_eval.provider_env import (  # noqa: E402
    DEFAULT_PROVIDER_ENV_PATH,
    KNOWN_KEYS,
    credential_presence,
    load_provider_env,
    parse_provider_env,
    provider_env_path,
)

SAMPLE = """\
# a comment
SILICONFLOW_API_KEY=chat-value
OPENAI_API_KEY=chat-value

EMBEDDING_API_KEY="embedding-value"
RERANKER_API_KEY='reranker-value'
# SILICONFLOW_EMBEDDING_API_KEY=commented-out
UNRELATED_SECRET=should-be-ignored
MALFORMED_LINE
"""


def _write(tmp_path: Path, text: str = SAMPLE) -> Path:
    path = tmp_path / "provider.env"
    path.write_text(text, encoding="utf-8")
    return path


def test_parses_known_keys_only(tmp_path):
    parsed = parse_provider_env(_write(tmp_path))
    assert parsed["SILICONFLOW_API_KEY"] == "chat-value"
    assert parsed["OPENAI_API_KEY"] == "chat-value"
    assert parsed["EMBEDDING_API_KEY"] == "embedding-value"
    assert parsed["RERANKER_API_KEY"] == "reranker-value"
    # Commented out, unknown, and malformed lines must not be exported.
    assert "SILICONFLOW_EMBEDDING_API_KEY" not in parsed
    assert "UNRELATED_SECRET" not in parsed
    assert set(parsed) <= set(KNOWN_KEYS)


def test_missing_file_yields_no_keys(tmp_path):
    assert parse_provider_env(tmp_path / "absent.env") == {}


def test_export_prefix_is_accepted(tmp_path):
    parsed = parse_provider_env(_write(tmp_path, "export SILICONFLOW_API_KEY=abc\n"))
    assert parsed["SILICONFLOW_API_KEY"] == "abc"


def test_environment_wins_over_the_file(tmp_path, monkeypatch):
    monkeypatch.setenv("SILICONFLOW_API_KEY", "from-environment")
    exported = load_provider_env(_write(tmp_path))
    assert "SILICONFLOW_API_KEY" not in exported
    assert os.environ["SILICONFLOW_API_KEY"] == "from-environment"


def test_override_replaces_the_environment_value(tmp_path, monkeypatch):
    monkeypatch.setenv("SILICONFLOW_API_KEY", "from-environment")
    exported = load_provider_env(_write(tmp_path), override=True)
    assert "SILICONFLOW_API_KEY" in exported
    assert os.environ["SILICONFLOW_API_KEY"] == "chat-value"


def test_loader_returns_names_only(tmp_path, monkeypatch):
    for key in KNOWN_KEYS:
        monkeypatch.delenv(key, raising=False)
    exported = load_provider_env(_write(tmp_path))
    assert set(exported) <= set(KNOWN_KEYS)
    # No exported name may carry the value.
    for key in exported:
        assert "value" not in key


def test_credential_presence_reports_booleans_only():
    presence = credential_presence({"SILICONFLOW_API_KEY": "x", "EMBEDDING_API_KEY": ""})
    assert presence["SILICONFLOW_API_KEY"] is True
    assert presence["EMBEDDING_API_KEY"] is False
    assert all(isinstance(value, bool) for value in presence.values())


def test_default_path_is_the_gitignored_secrets_file():
    assert DEFAULT_PROVIDER_ENV_PATH.name == "provider.env"
    assert DEFAULT_PROVIDER_ENV_PATH.parent.name == "secrets"


def test_path_can_be_overridden_by_environment(tmp_path, monkeypatch):
    target = _write(tmp_path)
    monkeypatch.setenv("CSAI_PROVIDER_ENV_FILE", str(target))
    assert provider_env_path() == target


def test_credential_file_is_git_ignored():
    """The real-credential file must never be committable by accident."""
    repo = _PROJECT_ROOT
    result = subprocess.run(
        ["git", "check-ignore", "-q", "secrets/provider.env"],
        cwd=repo,
        capture_output=True,
    )
    if result.returncode != 0 and not (repo / ".git").exists():
        pytest.skip("not a git checkout")
    assert result.returncode == 0, "secrets/provider.env is NOT git-ignored"


def test_default_lane_keeps_placeholder_credentials():
    """The tracked default lane must still hold placeholders.

    A real credential in ``.env`` / ``.env.test`` would silently turn the
    deterministic offline lane into an egress-capable lane, which
    ``tests/unit/test_offline_lane_contract.py`` exists to prevent. The
    authoritative "is this a placeholder" predicate is
    ``core.config.is_placeholder_api_key`` — reuse it instead of
    re-implementing a word list here.
    """
    from core.config import is_placeholder_api_key

    for name in (".env.test", ".env.example"):
        path = _PROJECT_ROOT / name
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        for line in text.splitlines():
            if line.startswith(("OPENAI_API_KEY=", "EMBEDDING_API_KEY=", "RERANKER_API_KEY=")):
                key = line.split("=", 1)[0]
                raw = line.split("=", 1)[1].strip()
                # An entry may be empty or carry only a trailing comment.
                value = raw.split("#", 1)[0].strip()
                if not value:
                    continue
                assert (
                    is_placeholder_api_key(value) is True
                ), f"{name} carries a non-placeholder credential for {key}"
