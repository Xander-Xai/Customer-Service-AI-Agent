"""Load real-provider credentials from the repository's git-ignored secrets file.

Why the credentials live in their own file
------------------------------------------
The default lane (``.env`` / ``.env.test``) **must** keep placeholder
credentials: ``tests/unit/test_offline_lane_contract.py`` asserts that a
placeholder is *not* egress permission
(``EMBEDDING_CREDENTIAL_USABLE`` / ``RERANKER_CREDENTIAL_USABLE`` must be
``False``), and the deterministic test lane must never be able to make a real
outbound request. Real credentials therefore live in ``secrets/provider.env``,
which is git-ignored and loaded **only** by the explicitly authorized
real-provider commands.

Precedence
----------
``os.environ`` wins over the file. A variable already present in the
environment is never overwritten, so an operator can always override a stored
credential for a single run without editing the file.

The file uses the shell-compatible ``KEY=value`` syntax with ``#`` comments.
Values are never logged, printed or returned by any helper in this module —
only the *names* of the variables that were loaded are exposed, so a plan can
report "credential present" without leaking a secret.
"""

from __future__ import annotations

import os
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[2]

#: Default location of the git-ignored credential file.
DEFAULT_PROVIDER_ENV_PATH = _PROJECT_ROOT / "secrets" / "provider.env"

#: Environment variable that overrides the credential file location.
PROVIDER_ENV_PATH_ENV = "CSAI_PROVIDER_ENV_FILE"

#: Variable names this loader understands. Unknown names in the file are
#: ignored rather than exported, so a stray entry cannot shadow an unrelated
#: environment variable.
KNOWN_KEYS: tuple[str, ...] = (
    "MINIMAX_API_KEY",
    "SILICONFLOW_API_KEY",
    "OPENAI_API_KEY",
    "SILICONFLOW_EMBEDDING_API_KEY",
    "EMBEDDING_API_KEY",
    "SILICONFLOW_RERANKER_API_KEY",
    "RERANKER_API_KEY",
)


def provider_env_path() -> Path:
    """Resolve the credential file path (never creates it)."""
    override = (os.environ.get(PROVIDER_ENV_PATH_ENV) or "").strip()
    if override:
        return Path(override).expanduser()
    return DEFAULT_PROVIDER_ENV_PATH


def parse_provider_env(path: Path | None = None) -> dict[str, str]:
    """Parse the credential file. Returns a mapping of *known* keys only."""
    target = path or provider_env_path()
    if not target.exists():
        return {}
    parsed: dict[str, str] = {}
    for raw_line in target.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        key, separator, value = line.partition("=")
        if not separator:
            continue
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key in KNOWN_KEYS and value:
            parsed[key] = value
    return parsed


def load_provider_env(path: Path | None = None, *, override: bool = False) -> tuple[str, ...]:
    """Load credentials into ``os.environ``.

    Returns the **names** of the variables that were exported (never their
    values). Variables already present in the environment are left untouched
    unless ``override=True``.
    """
    parsed = parse_provider_env(path)
    exported: list[str] = []
    for key, value in parsed.items():
        if not override and os.environ.get(key):
            continue
        os.environ[key] = value
        exported.append(key)
    return tuple(exported)


def credential_presence(env: dict[str, str] | None = None) -> dict[str, bool]:
    """Report which credential variables are available — names and booleans only."""
    source = env if env is not None else dict(os.environ)
    return {key: bool((source.get(key) or "").strip()) for key in KNOWN_KEYS}


__all__ = [
    "DEFAULT_PROVIDER_ENV_PATH",
    "KNOWN_KEYS",
    "PROVIDER_ENV_PATH_ENV",
    "credential_presence",
    "load_provider_env",
    "parse_provider_env",
    "provider_env_path",
]
