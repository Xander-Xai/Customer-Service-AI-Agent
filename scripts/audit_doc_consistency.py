#!/usr/bin/env python3
"""Deterministic guard for documentation/runtime drift (v3).

Discovery-based: scans active docs (README.md, CLAUDE.md, docs/**) and skips
explicit historical snapshots (archive/, milestone/, superpowers/, plans/,
marked banners). It reports drift as errors (exit 1) and soft observations as
warnings.

Checks:
  A. broken local markdown links (resolved strictly relative to the file)
  B. referenced scripts/tests/source files must exist
  C. public runtime config keys present in .env.example (strict)
  D. canonical model/config consistency: runtime fallback (AST-extracted from
     core/config.py) vs .env.example vs docker-compose explicit defaults
  E. OpenAPI snapshot drift (docs/openapi.json vs app.openapi() API surface —
     path→method map; full-JSON equality is fastapi/pydantic-version sensitive
     because requirements.txt floats those packages, so only the surface is a
     portable contract)
  F. RAG benchmark metadata integrity (total_queries == len(queries))
  G. prohibited stale current-state terminology in active docs
  H. referenced rag/core/web source files must exist
  I. hardcoded test counts framed as current truth (v3, rule A)
  J. canonical RAG evaluation command/doc references (v3, rules B/C)
  K. unproven current formal RAG metric claims while artifacts derive
      NOT_VERIFIED (v3, rule D)
   L. make targets referenced by current-truth docs must exist (v3, rule E)
   M. tracked+ignored repository hygiene (v3, rule F)
   V. distributed-runtime future-claim drift: an IMPLEMENTED capability
      (Celery worker / Redis per-thread lock / PostgreSQL checkpointer,
      derived from the filesystem) must never be described as future work
      in a CURRENT document
   W. docs index must link every current ADR/design/runbook for a shipped
      capability
   X. API reference surface anchor must equal app.openapi()
   Y. CURRENT docs describing multi-worker/multi-replica deployment must
      state PostgreSQL checkpoint + Redis session + Redis per-thread lock
   Z. no point-in-time audit snapshot may sit at the repository root where it
      escapes the guard scope
   Final-closeout guards: N. negative-existence claims (doc says a repo file
      is missing while it exists); P. stale fail-open embedding semantics
      (random-vector fallback); Q. unsupported latency absolutes (零延迟/
      亚毫秒/<10ms) without benchmark/estimate/historical context;
      R. production-grade status claims while production evidence is
      NOT_VERIFIED; S. env-shaped tokens in active docs must resolve to a
      real config surface or be marked historical/negative on the line;
      T. one canonical lifecycle vocabulary (no Active/Stable/Disposable/
      Snapshot markers); U. no accidental ``v6.4`` product-version claim.
  HITL / AgentRun state-machine guards (v5):
  AA. OpenAPI path/operation counts must be generator-derived; only the two
      generator-bound docs may carry a number
  AB. a CURRENT doc drawing the AgentRun state chain must include
      WAITING_APPROVAL (derived from runtime/statuses.py)
  AC. documented ``HITL_ENABLED`` default == core/config.py fallback
  AD. the realtime fast path (``/api/chat``) must not claim durable HITL coverage
  AE. real ERP writes must not be claimed VERIFIED
  AF. when the approval router is mounted, its endpoints must exist in
      docs/openapi.json and be documented in the API reference
  AG. a CURRENT doc must not claim the MCP adapter is absent from main
  AH. a CURRENT doc must not present provider auth / HTTP 401 as the
      definitive current RAG blocker
   AI. a CURRENT doc must not revive the superseded 'RAG blocker unresolved /
       Issue #99 still pending or unreproduced' framing (the #99 provenance
       audit is complete on main; the current blocker is DATASET_DEFECT)
   AJ. every Mermaid node declaration must sit on its own line (no same-line
       ``A[x] B[y]`` and no node declared inline on an edge), the form GitHub's
       Mermaid parser reliably renders

Historical docs (with an explicit HISTORICAL banner) are excluded from
terminology checks but still pass through link/reference checks unless they
are excluded entirely.
"""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))
DOC_SUFFIXES = {".md", ".rst", ".txt"}
SKIP_PARTS = {
    ".git",
    "node_modules",
    "dist",
    "__pycache__",
    ".venv",
    ".worktrees",
    ".claude",
    "htmlcov",
    "logs",
    "chat_sessions",
    "web/static",
}
# Directories whose content is snapshot/historical by semantics (not scanned
# for current-state terminology; broken-link checking is also skipped because
# snapshots may reference files as they existed at audit time).
HISTORICAL_DIRS = (
    "archive",
    "milestone",
    "superpowers",
    "chat-records",
    "audit",
    "reports",
)
# Small explicit exclude list for files that are snapshots by convention.
EXCLUDE_FILES = {
    Path("docs/reports/releases/changelog.md"),  # release history, snapshot per section
}
HISTORICAL_MARKER = "HISTORICAL AUDIT SNAPSHOT"
# A banner is a document *declaring itself* historical, so it must be a
# blockquote line in the preamble (canonical form: line 3, right under the H1)
# that OPENS with the marker — optional emphasis and any trailing qualifier
# (`/ SUPERSEDED`, `(2026-06-17)`, `— 2026-10-02.`) are allowed.
#
# A bare substring test over the first 2000 characters cannot tell a
# self-declaration from prose that merely *names* the concept: CLAUDE.md
# explains that `docs/reports/plans/**` reports are historical snapshots, and
# that sentence silently excluded the whole file from the active scan. Naming
# the concept is not the same as declaring the document historical.
HISTORICAL_BANNER_RE = re.compile(
    r"^>+[ \t]*(?:\[![A-Za-z]+\][ \t]*)?(?:\*\*|__|\*|_)?[ \t]*" r"HISTORICAL\s+AUDIT\s+SNAPSHOT",
    re.IGNORECASE,
)

ACTIVE_EXTRA = [
    Path("README.md"),
    Path("CLAUDE.md"),
    Path("AGENTS.md"),
    Path("CONTRIBUTING.md"),
    Path("docs/README.md"),
    # Public-repository data-provenance declaration. It is a CURRENT statement
    # about what this repository ships, not a dated audit snapshot, so it is
    # scanned as an active doc (links, env coverage, stale terminology, ...).
    Path("DATA_PROVENANCE.md"),
    # Root security policy: a CURRENT boundary/disclosure statement, not a
    # dated audit snapshot. Keep it under the same guards as DATA_PROVENANCE.
    Path("SECURITY.md"),
]
# Historical root audit snapshots (TOOL_RESULT_CACHE_REUSE_AUDIT.md /
# TOOL_RESULT_V2_AUDIT_REPORT.md) were moved to docs/reports/audit/ during the
# 2026-10-01 repository truth alignment; reports/ is a HISTORICAL_DIR, so they
# are excluded from the active scan by directory semantics (no root exception).

# Canonical runtime defaults that must agree across code / example / compose.
CANONICAL_MODEL_KEYS = {
    "OPENAI_MODEL": "model",
    "OPENAI_BASE_URL": "base_url",
    "LLM_PROVIDER": "provider",
    "EMBEDDING_MODEL": "embedding_model",
    "RERANKER_MODEL": "reranker_model",
}

# Public runtime keys that must appear in .env.example (deployment template).
REQUIRED_ENV_KEYS = [
    "LLM_PROVIDER",
    "OPENAI_MODEL",
    "OPENAI_BASE_URL",
    "LLM_MAX_TOKENS",
    "HTTP_TIMEOUT",
    "LLM_ROUTER_TIMEOUT",
    "EMBEDDING_MODEL",
    "EMBEDDING_BASE_URL",
    "EMBEDDING_DIM",
    "RERANKER_MODEL",
    "RERANKER_BASE_URL",
    "HYBRID_SEARCH_ENABLED",
    "VECTOR_DB_MODE",
    "QDRANT_HOST",
    "QDRANT_PORT",
]

# Stale terms that must not be described as current in active docs.
STALE_CURRENT_TERMS = [
    r"Qwen/Qwen2\.5-7B-Instruct",
    r"Qwen2\.5-7B-Instruct",
    r"Qwen2\.5-7B",
    r"bge-small-zh-v1\.5",
    r"text2vec-base-chinese",
    r"all-MiniLM-L6-v2",
    r"ChromaDB",
]
# Hardcoded stale counts / claims (must not appear as current facts).
STALE_COUNT_TERMS = [
    r"1,?361\+?",
    r"1400\+ tests",
    r"5000\+ 条测试",
    r"共 5000\+ 条",
    r"55 个 HTTP 路径",
    r"55 HTTP paths",
]
# Allow phrases that explicitly frame history (line-level context allowance).
HISTORICAL_CONTEXT = re.compile(
    r"历史|Historical|historical|snapshot|快照|基线|baseline|时期|当时|改进前|旧|曾经|"
    r"Superseded|superseded|已移除|迁移|ADR-003|ADR-004|v4\.2 时期|2026-06",
)

# ---- Guard N: active docs claiming a repo file does NOT exist while it does.
# Binds the negative claim to the path (before via 不包含…, after via 已删除/…)
# so unrelated "移除" wording on the same line does not false-positive.
NEG_CONTAINS_RE = re.compile(r"不包含|不含|不包括|不提供|not (?:include|ship)")
NEG_AFTER_RE = re.compile(r"已删除|已弃用|不存在|not exist|no longer|removed")
REPO_FILE_RE = re.compile(
    r"(?:scripts|tests|rag|core|cache|agents|api|llm|web/src|docs|deploy|auth|db|erp|media|alerts|knowledge)"
    r"/[A-Za-z0-9_./-]+\.(?:py|js|ts|json|yml|yaml|sh|md|html)"
)

# ---- Guard P: stale fail-open embedding semantics. The current
# cache/response_cache.py is fail-closed (embedding unavailable -> skip L2,
# NEVER a random-vector fallback); any doc/source text reintroducing the
# random-vector fallback claim is stale.
STALE_RANDOM_VECTOR_RE = re.compile(r"随机向量|random\s+vector|random-vector", re.IGNORECASE)
STALE_RANDOM_VECTOR_NEGATED_RE = re.compile(
    r"绝不|不要|禁止|不使用|不用|不再使用|无随机向量|没有随机向量|"
    r"never\s+use|no\s+random|without\s+random|never\s+creates?",
    re.IGNORECASE,
)

# ---- Guard Q: unsupported latency absolutes in current-truth/active docs.
LATENCY_ABSOLUTE_RE = re.compile(
    r"零延迟|零耗时|(?<![0-9])0\s*ms|零毫秒|亚毫秒|微秒级|毫秒级响应|"
    r"(?:<|&lt;|低于|≤|以内)\s*\d+\s*ms",
    re.IGNORECASE,
)
LATENCY_ALLOWED_RE = re.compile(
    r"估算|估计|estimate|设计目标|design target|目标值|不宣称|无法保证|取决于|"
    r"视.*而定|未测量|NOT_MEASURED|benchmark|基准|历史|Historical|snapshot|快照|当时|"
    r"旧|曾经|Superseded|迁移|已移除|2026-06"
)

# ---- Guard R: production-readiness framing. Production validation evidence
# (provider auth / billing / latency / real ERP) is NOT_VERIFIED; active docs
# may describe production-oriented design but must not claim production-grade
# status. Changelog/version-table rows are historical by construction.
PRODUCTION_CLAIM_RE = re.compile(
    r"(?:做到|达到)(?:了)?\s*生产级|已(?:做到|达到)生产级|生产级系统|生产级架构|"
    r"生产级多智能体|生产级平台|生产级客服|已完成生产验收|生产验收完成|生产验收通过|"
    r"已上线|上线验收通过|production-ready(?:\s+system)?|production validated",
    re.IGNORECASE,
)
PRODUCTION_ALLOWED_RE = re.compile(
    r"不宣称|不会宣称|不能直接宣称|不得宣称|无法宣称|尚未|未完成|没有完成|"
    r"NOT_VERIFIED|NOT_MEASURED|NOT_AVAILABLE|生产级要求|生产级目标|生产级设计|"
    r"生产化|production-oriented|面向生产|目标|estimate|估算|历史|Historical|"
    r"snapshot|快照|当时|Superseded|2026-06"
)
VERSION_TABLE_ROW_RE = re.compile(r"^\|\s*\*{0,2}v\d+\.\d+", re.IGNORECASE)

# ---- Guard S: env-shaped tokens referenced in active docs must resolve to a
# real config surface (core/config.py constant, env read in code,
# .env.example/.env.test key, compose/workflow env) or be marked
# historical/negative on the same line. Mechanizes the stale-env-name drift
# class (e.g. CACHE_TTL_PRODUCT / DB_POOL_SIZE previously drifted through
# production-operations-guide.md unchecked).
ENV_TOKEN_RE = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b")
# A line only carries an env-reference risk when the token appears in an
# env-usage context: KEY=value, yaml env entry (`KEY:` at line start), or the
# line names it as a 环境变量/.env/export/getenv surface. Bare mentions of
# code constants (NEGATION_PAIRS), audit labels, or shell placeholders stay
# out of scope.
ENV_USAGE_CONTEXT_RE = re.compile(r"环境变量|\.env|export\s|getenv|ENV\b|env\s*:", re.IGNORECASE)
ENV_ASSIGN_SHAPE_RE = re.compile(r"^\s*(?:-\s*)?[A-Z][A-Z0-9_]*\s*[:=]")
ENV_NEGATIVE_BEFORE_RE = re.compile(
    r"(?:不存在|已移除|已删除|已弃用|已废弃|废止|无|removed|deleted|deprecated|"
    r"no\s+longer)[\s/A-Za-z0-9_.,、（）()／]*$",
    re.IGNORECASE,
)
# Tokens that are env-shaped but are not environment variables: evidence
# status codes, failure-taxonomy labels, ERP table names, placeholders,
# timestamp formats, script-internal constants.
ENV_NON_VAR_ALLOWLIST = {
    "APPLICATION_MEASURED",
    "ATTACKER_IP",
    "AUTH_FAILED",
    "BD_CUSTOMER",
    "BD_MATERIAL",
    "BLOCKED_BY_AUTHENTICATION",
    "BLOCKED_VECTOR_INDEX",
    "EMBEDDING_PROVIDER_AUTH",
    "EMBEDDING_PROVIDER_UNAVAILABLE",
    "FUSION_RRF",
    "GOLD_NOT_INDEXED",
    "HALF_OPEN",
    "LOCAL_ONLY",
    "LOW_RANK",
    "MISS_ALL",
    "NON_RETRYABLE",
    "NOT_AVAILABLE",
    "NOT_MEASURED",
    "NOT_VERIFIED",
    "PROVIDER_AUTH",
    "PROVIDER_ERROR",
    "PROVIDER_REPORTED",
    "REAL_API_SYNTHETIC_ENV",
    "RERANKER_PROVIDER_AUTH",
    "RERANKER_PROVIDER_DEGRADED",
    "SAL_ORDER",
    "STK_INVENTORY",
    "VECTOR_INDEX_EMPTY",
    "WARM_QUERIES",
    "WELCOME_HTML",
    "YYYYMMDD_HHMMSS",
    "YOUR_API_KEY",
}


def is_historical_dir(rel: Path) -> bool:
    return any(part in HISTORICAL_DIRS for part in rel.parts)


def has_historical_banner(text: str) -> bool:
    """True only when the document declares *itself* historical.

    The banner must be a blockquote line inside the preamble — the leading run
    of blank / heading / blockquote lines, i.e. everything before the body. A
    mention of the marker in body prose describes the concept (CLAUDE.md naming
    what `docs/reports/plans/**` is; docs/README.md describing a directory) and
    must never exclude an otherwise-current document from the active scan.
    """
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not stripped.startswith(">"):
            break
        if HISTORICAL_BANNER_RE.match(stripped):
            return True
    return False


def is_decision_doc(rel: Path) -> bool:
    return "decisions" in rel.parts


def is_plan_report(rel: Path) -> bool:
    return "reports" in rel.parts and "plans" in rel.parts


def discover_docs(root: Path = ROOT) -> list[Path]:
    """Active docs = README/CLAUDE/docs tree minus historical dirs/banners."""
    docs: list[Path] = []
    seen = set()
    for extra in ACTIVE_EXTRA:
        p = root / extra
        if not p.exists():
            continue
        # Explicit extras still honor the historical-banner rule: a document
        # bannered HISTORICAL AUDIT SNAPSHOT must never be scanned as current
        # truth just because it is listed in ACTIVE_EXTRA.
        if has_historical_banner(p.read_text(encoding="utf-8", errors="replace")):
            continue
        docs.append(p)
        seen.add(extra)
    docs_root = root / "docs"
    for p in sorted(docs_root.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in DOC_SUFFIXES:
            continue
        rel = p.relative_to(root)
        if rel in seen:
            continue
        if rel in EXCLUDE_FILES:
            continue
        if is_historical_dir(rel) or is_plan_report(rel):
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        if has_historical_banner(text):
            continue
        docs.append(p)
        seen.add(rel)
    return docs


def markdown_link_targets(text: str):
    for match in re.finditer(r"\[[^\]]*\]\(([^)]+)\)", text):
        target = match.group(1).split("#", 1)[0].strip().strip("<>")
        if not target or "://" in target or target.startswith("mailto:"):
            continue
        yield target


def check_links(path: Path, text: str, errors: list[str], root: Path = ROOT) -> None:
    for target in markdown_link_targets(text):
        resolved = path.parent / target
        if not resolved.exists():
            errors.append(
                f"broken local link: {path.relative_to(root)} -> {target} "
                f"(docs must use ../../ for repo-root files)"
            )


def check_file_refs_line_aware(path: Path, text: str, errors: list[str], root: Path = ROOT) -> None:
    """Line-aware variant: a referenced file missing on disk is only an error when
    the line describes it as a current entry point. Lines marked with historical
    context (修复方案 / 已移除 / 已删除 / 历史) are tolerated."""
    for line_no, line in enumerate(text.splitlines(), 1):
        refs = re.findall(
            r"(?:scripts|tests|rag|core|cache|agents|api|llm|web/src)/[A-Za-z0-9_./-]+\.(?:jsonl|json|yml|yaml|py|js)",
            line,
        )
        if not refs:
            continue
        if HISTORICAL_CONTEXT.search(line):
            continue
        for ref in refs:
            if any(ch in ref for ch in "*<"):
                continue
            candidates = [path.parent / ref, root / ref]
            if not any(c.exists() for c in candidates):
                errors.append(
                    f"missing referenced file: {path.relative_to(root)}:{line_no} -> {ref}"
                )


def check_env_coverage(errors: list[str], root: Path = ROOT) -> None:
    config = (root / "core/config.py").read_text(encoding="utf-8")
    env_example = (root / ".env.example").read_text(encoding="utf-8")
    env_keys = set(re.findall(r"^([A-Z][A-Z0-9_]+)=", env_example, re.MULTILINE))
    public_tool_flags = re.findall(r'os\.getenv\("(TOOL_RESULT_[A-Z0-9_]+)"', config)
    missing_flags = sorted(set(public_tool_flags) - env_keys)
    errors.extend(f"public config missing from .env.example: {name}" for name in missing_flags)
    # Strict contract: every REQUIRED_ENV_KEY must be present in .env.example.
    # Presence in core/config.py does NOT satisfy this — internal-only runtime
    # config must be removed from REQUIRED_ENV_KEYS (with a reason), not
    # quietly excused because it happens to exist in config.py.
    for key in REQUIRED_ENV_KEYS:
        if key not in env_keys:
            errors.append(f".env.example missing required key: {key}")


# Defaults accepted by config.py's env helpers. Values are AST literal
# constants, so we can read them without executing the module.
_ENV_HELPER_NAMES = {"os.getenv", "getenv", "_int_env", "_float_env"}


def _call_key_and_default(call: ast.Call) -> tuple[str | None, object | None]:
    """Extract (env_key, default) from a helper call like os.getenv("K", "d")."""
    if not call.args:
        return None, None
    key_node = call.args[0]
    if not isinstance(key_node, ast.Constant) or not isinstance(key_node.value, str):
        return None, None
    key = key_node.value
    default = None
    if len(call.args) >= 2:
        default = getattr(call.args[1], "value", None)
    elif call.keywords:
        for kw in call.keywords:
            if kw.arg in {"default", "default_value"}:
                default = getattr(kw.value, "value", None)
    return key, default


def extract_runtime_env_defaults(config_path: Path) -> dict[str, str]:
    """AST-extract env-var fallback defaults from core/config.py.

    Recognizes assignments of the form
      KEY = os.getenv("KEY", "default")
      KEY = _int_env("KEY", 123)
      KEY = _float_env("KEY", 1.0)
    and returns {KEY: default} (as strings, matching .env/compose semantics).
    Values that are not plain constants (conditional expressions, computed
    fallbacks) are skipped rather than guessed.
    """
    tree = ast.parse(config_path.read_text(encoding="utf-8"))
    defaults: dict[str, str] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        target = node.targets[0] if len(node.targets) == 1 else None
        if not isinstance(target, ast.Name) or not isinstance(target.id, str):
            continue
        if not isinstance(node.value, ast.Call):
            continue
        func = node.value.func
        dotted = ""
        if isinstance(func, ast.Attribute):
            base = getattr(func.value, "id", "")
            dotted = f"{base}.{func.attr}" if base else func.attr
        elif isinstance(func, ast.Name):
            dotted = func.id
        if dotted not in _ENV_HELPER_NAMES:
            continue
        key, default = _call_key_and_default(node.value)
        if key is None or default is None:
            continue
        if isinstance(default, bool):  # os.getenv(..., "true") str vs bool guard
            continue
        defaults[key] = str(default)
    return defaults


def _compose_default(compose_text: str, key: str) -> str | None:
    """Explicit Compose default like KEY=${KEY:-value}; None when Compose does
    not override the key at all (which is allowed)."""
    m = re.search(rf"{key}=\$\{{{key}:-([^}}]+)\}}", compose_text)
    return m.group(1) if m else None


def _env_value(text: str, key: str) -> str | None:
    m = re.search(rf"^{key}=([^\s#]+)", text, re.MULTILINE)
    return m.group(1) if m else None


def check_canonical_config(errors: list[str], root: Path = ROOT) -> None:
    config_path = root / "core/config.py"
    env_example = (root / ".env.example").read_text(encoding="utf-8")
    compose = (root / "deploy/compose/docker-compose.yml").read_text(encoding="utf-8")
    runtime_defaults = extract_runtime_env_defaults(config_path)
    for key in CANONICAL_MODEL_KEYS:
        runtime = runtime_defaults.get(key)
        template = _env_value(env_example, key)
        compose_v = _compose_default(compose, key)
        values = {
            "core/config.py": runtime,
            ".env.example": template,
            "docker-compose.yml": compose_v,
        }
        present = {k: v.strip() for k, v in values.items() if v}
        if runtime is not None and len(set(present.values())) > 1:
            errors.append(
                f"canonical {key} drift: {present} (all present defaults must "
                f"match runtime fallback per ADR-007/008)"
            )


def _openapi_surface(paths: dict) -> dict[str, list[str]]:
    """Environment-portable API surface: path → sorted method list.

    Full JSON equality of the paths object is fastapi/pydantic-version
    sensitive (requirements.txt floats both), so the drift contract is the
    surface, not the serialized schema content.
    """
    return {path: sorted(ops.keys()) for path, ops in sorted(paths.items())}


def check_openapi_snapshot(errors: list[str], root: Path = ROOT) -> None:
    snapshot = root / "docs/openapi.json"
    if not snapshot.exists():
        errors.append("docs/openapi.json missing (run scripts/generate_openapi.py)")
        return
    # Fail closed: only an ImportError (a dependency genuinely absent from this
    # environment) is a tolerated warning. Application import regressions,
    # route-registration errors and ``app.openapi()`` schema-construction
    # failures are audit errors, otherwise the advertised OpenAPI audit could
    # report OK while the application is broken.
    try:
        from api.app_factory import app  # noqa: PLC0415
    except ImportError as exc:
        warnings_append(
            f"OpenAPI live spec unavailable (missing dependency {exc.__class__.__name__}: {exc})"
        )
        return
    except Exception as exc:  # noqa: BLE001 - application import regression
        errors.append(
            f"OpenAPI app import regression: {exc.__class__.__name__}: {exc} "
            f"(api.app_factory.{'app'} failed to import)"
        )
        return
    try:
        live = app.openapi()
    except Exception as exc:  # noqa: BLE001 - schema construction regression
        errors.append(
            f"OpenAPI schema construction failed: {exc.__class__.__name__}: {exc} "
            f"(app.openapi() must not fail; audit is fail-closed)"
        )
        return
    current = json.loads(snapshot.read_text(encoding="utf-8"))
    live_surface = _openapi_surface(live["paths"])
    snapshot_surface = _openapi_surface(current.get("paths", {}))
    if len(snapshot_surface) != len(live_surface):
        errors.append(
            f"OpenAPI path-count drift: docs/openapi.json={len(snapshot_surface)} "
            f"vs app.openapi()={len(live_surface)}"
        )
    elif snapshot_surface != live_surface:
        errors.append(
            "OpenAPI snapshot drift: API surface (path→methods) differs from app.openapi()"
        )
    if current.get("info", {}).get("version") != live.get("info", {}).get("version"):
        errors.append("OpenAPI version drift: docs/openapi.json != app.openapi() info.version")


def warnings_append(msg: str) -> None:  # noqa: D401 (helper keeps naming clear)
    globals().setdefault("_WARNINGS", []).append(msg)


def check_benchmark_metadata(errors: list[str], root: Path = ROOT) -> None:
    bench = root / "tests/eval/rag_benchmark.json"
    if not bench.exists():
        errors.append("tests/eval/rag_benchmark.json missing")
        return
    data = json.loads(bench.read_text(encoding="utf-8"))
    declared = data.get("metadata", {}).get("total_queries")
    actual = len(data.get("queries", []))
    if declared != actual:
        errors.append(
            f"RAG benchmark metadata mismatch: total_queries={declared} != len(queries)={actual}"
        )


def check_stale_terms(
    docs: list[Path], warnings: list[str], errors: list[str], root: Path = ROOT
) -> None:
    for path in docs:
        rel = path.relative_to(root)
        text = path.read_text(encoding="utf-8", errors="replace")
        if is_decision_doc(rel) or is_plan_report(rel):
            # ADRs keep their historical wording; their Status line carries supersession.
            continue
        for line_no, line in enumerate(text.splitlines(), 1):
            if HISTORICAL_CONTEXT.search(line):
                continue
            for pattern in STALE_CURRENT_TERMS:
                if re.search(pattern, line):
                    errors.append(
                        f"stale current-state term '{pattern}' in {rel}:{line_no} "
                        f"(frame it as historical or update the claim)"
                    )
            for pattern in STALE_COUNT_TERMS:
                if re.search(pattern, line):
                    errors.append(
                        f"stale hardcoded count '{pattern}' in {rel}:{line_no} "
                        f"(derive counts dynamically)"
                    )


# ---------------------------------------------------------------------------
# v3 drift rules (RAG evidence pipeline epoch)
# ---------------------------------------------------------------------------

# (I) Hardcoded test-collector counts framed as current truth. Active docs
# must derive counts dynamically (`pytest --collect-only -q` / `npm test`);
# dated historical snapshots are exempt via discovery/historical banners.
CURRENT_TEST_COUNT_PATTERNS = [
    (
        re.compile(r"收集\D{0,10}\d{3,}\s*(?:个|条)?\s*(?:测试|用例|tests?)"),
        "hardcoded pytest collected count framed as current",
    ),
    (
        re.compile(r"pytest --collect-only.{0,80}?\d{3,}\s*(?:个|条)?\s*(?:测试|用例|tests?)"),
        "hardcoded pytest collected count framed as current",
    ),
    (
        re.compile(r"(?:用例|测试)(?:总数|数量)\s*(?:约|=|为|:：)?\s*\d{3,}"),
        "hardcoded test-count claim framed as current",
    ),
    (
        re.compile(r"npm test\b[^|\n]{0,40}=\s*\d+\s*/\s*\d+"),
        "hardcoded npm test N/N framing (current-truth claim)",
    ),
    (
        re.compile(r"(?:all\s*|所有\s*|全部\s*)\d+\s*tests?\s*(?:pass|passed|通过)", re.IGNORECASE),
        "fixed 'all N tests pass' framing",
    ),
]
# Lines that explicitly frame counts as dynamic command output are allowed.
DYNAMIC_COUNT_FRAMING = re.compile(
    r"npm test`?[^。\n]{0,12}(?:输出|结果)|输出为准|当前输出|以命令输出"
)

# (J) Canonical RAG documentation reference required in entry-point docs.
CANONICAL_RAG_DOC = "docs/reference/rag-evaluation.md"
RAG_ENTRY_DOCS = [
    "README.md",
    "CLAUDE.md",
    "docs/reference/current-state.md",
]
# Canonical RAG evaluation make targets that must be wired to the canonical
# evaluation scripts in the Makefile.
RAG_EVAL_MAKE_TARGETS = (
    "rag-eval-649",
    "rag-eval-649-preflight",
    "rag-eval-649-smoke",
    "rag-eval-import",
)

# (K) Metric families that must not be claimed as current formal numbers while
# the artifact-derived status is NOT_VERIFIED (via rag_evidence_status.py).
UNPROVEN_CURRENT_METRIC = re.compile(
    r"current.{0,24}(?:Hit@?\d|MRR|NDCG|Recall@\d)\D{0,12}\d{1,3}(?:\.\d+)?\s*%"
    r"|当前(?:的)?\s*(?:Hit@?\d|MRR|NDCG|Recall@\d).{0,20}\d{1,3}(?:\.\d+)?\s*%",
    re.IGNORECASE,
)
METRIC_PROVENANCE_RE = re.compile(
    r"artifact|provenance|历史|historical|快照|snapshot|估算|estimate|fixture|"
    r"预计|目标|design goal|待重跑|待验证|NOT_VERIFIED|未验证",
    re.IGNORECASE,
)

# (K2) The current-truth doc set. Every one of these must state the formal RAG
# evidence status explicitly AND agree with the artifact-derived status
# (``check_rag_status_agreement``). Listed once here so Rule K (numeric metric
# claims) and Rule K2 (status agreement) can never cover different doc sets —
# a doc guarded by one rule but not the other is exactly the drift issue #53
# describes.
CURRENT_TRUTH_DOCS: tuple[Path, ...] = (
    Path("README.md"),
    Path("CLAUDE.md"),
    Path("docs/reference/current-state.md"),
    Path("docs/reference/rag-evaluation.md"),
    Path("docs/evaluation/production-evidence.md"),
)

# (L) make targets referenced by current-truth docs must be defined.
# Guard O generalization: ANY active doc referencing `make <target>` (not just
# the RAG eval targets or a fixed doc list) must point at a defined target.
MAKE_TARGET_REF_RE = re.compile(
    r"\bmake\s+(rag-eval-649-preflight|rag-eval-649-smoke|rag-eval-import|rag-eval-649|eval-rag)\b"
)
MAKE_ANY_TARGET_RE = re.compile(r"\bmake\s+([A-Za-z][A-Za-z0-9_-]*)")
# English-verb false positives ("can make a cached read stale").
MAKE_STOP_TARGETS = {
    "a",
    "an",
    "the",
    "it",
    "its",
    "sure",
    "use",
    "up",
    "of",
    "in",
    "on",
    "at",
    "to",
    "for",
    "and",
    "or",
    "that",
    "this",
    "all",
    "any",
    "no",
    "not",
    "me",
    "my",
    "your",
    "our",
    "them",
    "they",
    "we",
    "be",
    "been",
    "is",
    "are",
    "was",
    "were",
    "do",
    "does",
    "did",
    "done",
    "made",
    "sense",
    "difference",
    "decision",
    "call",
    "note",
    "few",
    "lot",
    "one",
}

# (M) Tracked files the repo deliberately keeps despite ignore patterns
# (documented in docs/reports/audit/**).
TRACKED_IGNORED_ALLOWED = {"CLAUDE.md"}


def text_lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8", errors="replace").splitlines()


def formal_rag_metrics(root: Path = ROOT) -> str:
    """Artifact-derived RAG formal-metric status (drives rule K).

    Single source of truth: ``scripts/rag_evidence_status.py`` derives the
    status ONLY from provenance-bearing formal artifacts under
    ``artifacts/evaluation/rag-649/**/report.json``. Markdown text is never
    consulted here — docs cannot own (or promote) the evidence state.
    Returns "VERIFIED" or NOT_VERIFIED (fail-closed).
    """
    from rag_evidence_status import derive_rag_formal_status

    status = derive_rag_formal_status(root)["rag_formal_metrics_status"]
    return str(status)


def check_test_count_framing(docs: list[Path], errors: list[str], root: Path = ROOT) -> None:
    """Rule I: numbered test counts must not be written as current truth in
    active docs; dynamic framing (以 … 输出为准) is allowed."""
    for path in docs:
        rel = path.relative_to(root)
        for line_no, line in enumerate(text_lines(path), 1):
            for pattern, reason in CURRENT_TEST_COUNT_PATTERNS:
                m = pattern.search(line)
                if not m:
                    continue
                if DYNAMIC_COUNT_FRAMING.search(line):
                    continue
                errors.append(
                    f"hardcoded test count framed as current truth ({reason}) "
                    f"in {rel}:{line_no} — derive counts with "
                    f"`pytest --collect-only -q` / `npm test`"
                )


def check_rag_eval_references(docs: list[Path], errors: list[str], root: Path = ROOT) -> None:
    """Rules J: the canonical RAG evaluation process must be resolvable —
    canonical doc exists, Makefile wires the documented targets to the
    canonical scripts, entry docs link the canonical reference, and the
    canonical doc itself carries the evidence-pipeline vocabulary."""

    canonical = root / CANONICAL_RAG_DOC
    if not canonical.exists():
        errors.append(f"canonical RAG evaluation reference missing: {CANONICAL_RAG_DOC}")
        return

    makefile = root / "Makefile"
    if not makefile.exists():
        errors.append("Makefile missing: canonical RAG evaluation commands cannot be resolved")
    else:
        mk = makefile.read_text(encoding="utf-8")
        # Canonical RAG evaluation make targets and the scripts they must invoke.
        for name in RAG_EVAL_MAKE_TARGETS:
            if not re.search(
                rf"^{name}:[^\n]*\n(?:\t[^\n]*\n)*?\tpython3 scripts/(evaluate_rag|import_eval_corpus)\.py",
                mk,
                re.MULTILINE,
            ):
                errors.append(
                    f"Makefile target `{name}` missing or not wired to the "
                    f"canonical evaluation script "
                    f"(scripts/evaluate_rag.py / import_eval_corpus.py)"
                )

    entry_rels = {Path(rel_str) for rel_str in RAG_ENTRY_DOCS}
    for doc in docs:
        rel = doc.relative_to(root)
        if rel not in entry_rels or doc == canonical:
            continue
        text = doc.read_text(encoding="utf-8", errors="replace")
        if "rag-evaluation.md" not in text:
            errors.append(
                f"{rel} presents RAG evaluation content but does not link the "
                f"canonical reference {CANONICAL_RAG_DOC}"
            )

    ctext = canonical.read_text(encoding="utf-8", errors="replace")
    for token in (
        "vector_only",
        "bm25_only",
        "hybrid_no_rerank",
        "hybrid_rerank",
        "all_queries",
        "retrieval_eligible",
        "full_gold_covered",
    ):
        if token not in ctext:
            errors.append(f"canonical RAG doc missing evidence-pipeline token: {token}")


def check_unproven_current_metrics(docs: list[Path], errors: list[str], root: Path = ROOT) -> None:
    """Rule K: metric claims must follow the ARTIFACT-derived status.

    - NOT_VERIFIED (no valid formal artifact): current-truth docs must not
      claim current Hit/MRR/NDCG percentages without a provenance qualifier.
    - VERIFIED (valid formal artifact): claims are allowed but must still bind
      to provenance (artifact reference / provenance wording) on the line;
      the provenance check is NEVER fully disabled.
    """
    from rag_evidence_status import (
        STATUS_NOT_VERIFIED,
        STATUS_VERIFIED,
        derive_rag_formal_status,
    )

    evidence = derive_rag_formal_status(root)
    status = evidence["rag_formal_metrics_status"]
    if status not in (STATUS_NOT_VERIFIED, STATUS_VERIFIED):
        return  # defensive: nothing else may pass the gate
    truth_rels = set(CURRENT_TRUTH_DOCS)
    for path in docs:
        rel = path.relative_to(root)
        if rel not in truth_rels or rel == Path("docs/reference/rag-evaluation.md"):
            # The canonical doc states metric semantics and inherits the
            # artifact-derived status (that's rendered either way);
            continue
        for line_no, line in enumerate(text_lines(path), 1):
            if HISTORICAL_CONTEXT.search(line):
                continue
            if not UNPROVEN_CURRENT_METRIC.search(line):
                continue
            if METRIC_PROVENANCE_RE.search(line):
                continue
            if status == STATUS_NOT_VERIFIED:
                errors.append(
                    f"unproven current RAG metric claim in {rel}:{line_no} — "
                    f"formal 649-query metrics are NOT_VERIFIED (no valid formal "
                    f"artifact); add provenance or drop the number"
                )
            else:
                errors.append(
                    f"uncurrent-provenance RAG metric claim in {rel}:{line_no} — "
                    f"formal metrics derive VERIFIED from evidence artifact "
                    f"{evidence['rag_formal_artifact_path']}; bind the number to provenance "
                    f"(artifact reference) on the line"
                )


def check_rag_status_agreement(docs: list[Path], errors: list[str], root: Path = ROOT) -> None:
    """Rule K2 (issue #53): current-truth docs must AGREE with the derived status.

    ``check_unproven_current_metrics`` (Rule K) only fires on lines carrying a
    *numeric* metric claim. A line that merely states the evidence status in
    words carries no number, so the single invariant the status vocabulary
    exists to protect — "is the documented evidence state true?" — was
    unguarded, while ``derive_rag_formal_status`` was authoritative only in
    theory. The bidirectional logic already existed in
    ``scripts/project_facts.py`` but was reachable only through a manual
    ``project_facts.py --check <doc>`` invocation and was never called by this
    repo-wide audit, which is why ``make audit-docs`` reported OK while
    ``current-state.md`` asserted NOT_VERIFIED against a derived VERIFIED.

    Three holes are closed here:

    1. the shared ``formal_status_agreement_problems`` rule is actually called,
       so the audit and the single-doc CLI cannot drift;
    2. every current-truth doc is covered, and *silence* is an error — a doc
       that quietly drops its status line would otherwise leave the guard
       permanently, silently satisfied;
    3. the doc set is resolved from ``root`` rather than taken from the
       discovered ``docs`` list, because these five paths are a fixed contract
       and not every one of them necessarily survives doc discovery (CLAUDE.md
       currently does not — see issue #66). Discovery must not decide which
       truth-documents are guarded.

    The derived status is authoritative; the docs are a projection of it.
    """
    from rag_evidence_status import (
        STATUS_NOT_VERIFIED,
        STATUS_VERIFIED,
        claimed_doc_formal_status,
        derive_rag_formal_status,
        formal_status_agreement_problems,
    )

    evidence = derive_rag_formal_status(root)
    status = evidence["rag_formal_metrics_status"]
    if status not in (STATUS_NOT_VERIFIED, STATUS_VERIFIED):
        return  # defensive: nothing else may pass the gate

    del docs  # the current-truth set is a fixed contract, not a discovered one

    for rel in CURRENT_TRUTH_DOCS:
        path = root / rel
        if not path.is_file():
            errors.append(
                f"current-truth doc missing: {rel} is part of the RAG "
                f"status-agreement contract (derived status is {status}) but is "
                f"absent from the repository"
            )
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        claimed = claimed_doc_formal_status(text)
        errors.extend(formal_status_agreement_problems(claimed, status, str(rel)))
        if claimed is None:
            errors.append(
                f"current-truth doc states no formal RAG evidence status: {rel} "
                f"declares neither VERIFIED nor NOT_VERIFIED for the 649-query "
                f"formal metrics, so it is not covered by the status-agreement "
                f"guard (derived status is {status}); state it explicitly"
            )


def check_makefile_doc_targets(
    errors: list[str], root: Path = ROOT, docs: list[Path] | None = None
) -> None:
    """Rule L / Guard O: make targets referenced by active docs must exist in
    the Makefile (a missing Makefile is only tolerated when nothing is
    referenced — synthetic repos)."""
    mk_path = root / "Makefile"
    mk = mk_path.read_text(encoding="utf-8") if mk_path.exists() else None
    defined = set(re.findall(r"^([a-zA-Z][a-zA-Z0-9_-]*):", mk, re.MULTILINE)) if mk else set()
    referenced: list[tuple[str, Path]] = []
    if docs is None:
        docs = [
            root / rel
            for rel in ("README.md", "CLAUDE.md", "docs/reference/current-state.md")
            if (root / rel).exists()
        ]
    for doc in docs:
        text = doc.read_text(encoding="utf-8", errors="replace")
        for hit in re.findall(MAKE_TARGET_REF_RE, text):
            referenced.append((hit, doc))
        for hit in re.findall(MAKE_ANY_TARGET_RE, text):
            if hit in MAKE_STOP_TARGETS or hit.startswith("-"):
                continue
            referenced.append((hit, doc))
    for target, doc in referenced:
        if target not in defined:
            context = (
                "not defined in the Makefile"
                if mk is not None
                else "but the Makefile does not exist at all"
            )
            errors.append(
                f"{doc.relative_to(root) if root in doc.parents else doc} references "
                f"make target `{target}` {context}"
            )


def check_tracked_ignored_files(errors: list[str], warnings: list[str], root: Path = ROOT) -> None:
    """Rule M: repository hygiene — files both git-tracked and ignored must be
    surfaced (runtime sidecars/secrets accumulate here silently)."""

    tracked_ignored = git_tracked_ignored(root)
    if tracked_ignored is None:
        return
    for path in tracked_ignored:
        if path in TRACKED_IGNORED_ALLOWED:
            continue
        errors.append(
            f"repository hygiene: tracked+ignored file not removed from index: {path} "
            f"(git rm --cached it)"
        )


def git_tracked_ignored(root: Path = ROOT) -> list[str] | None:
    import subprocess

    try:
        out = subprocess.run(
            ["git", "ls-files", "-ci", "--exclude-standard"],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        # not a git repo (e.g. synthetic test fixture): skip quietly
        return None
    return [p for p in out.stdout.splitlines() if p.strip()]


def check_negative_existence_claims(docs: list[Path], errors: list[str], root: Path = ROOT) -> None:
    """Guard N: active docs must not claim a repo file is missing while it
    exists (and vice versa is covered by check_file_refs_line_aware). The
    negative claim must bind to the path (直接前缀 不包含…，或路径后紧跟
    已删除/已移除…), so unrelated "移除" wording on the same line is ignored."""

    for path in docs:
        rel = path.relative_to(root)
        for line_no, line in enumerate(text_lines(path), 1):
            refs = REPO_FILE_RE.findall(line)
            if not refs:
                continue
            for ref in refs:
                if any(ch in ref for ch in "*<"):
                    continue
                if not (root / ref).exists():
                    continue  # missing-file refs handled by file-ref guards
                claimed_missing = False
                for hit in re.finditer(re.escape(ref), line):
                    before = line[max(0, hit.start() - 40) : hit.start()]
                    after = line[hit.end() : hit.end() + 24]
                    if NEG_CONTAINS_RE.search(before) or NEG_AFTER_RE.match(after.strip()):
                        claimed_missing = True
                        break
                if claimed_missing:
                    errors.append(
                        f"negative-existence claim drift: {rel}:{line_no} says "
                        f"`{ref}` does not exist but the file is present in the "
                        f"repo — update the doc or the claim"
                    )


def check_stale_embedding_fallback(docs: list[Path], errors: list[str], root: Path = ROOT) -> None:
    """Guard P: the response cache is fail-closed on embedding failure
    (EmbeddingUnavailableError -> skip L2; never a random vector). Ban the
    random-vector fallback wording from cache source and active docs."""

    targets: list[tuple[Path, bool]] = [
        (root / "cache" / "response_cache.py", False),
    ]
    for doc in docs:
        targets.append((doc, True))
    for path, is_doc in targets:
        if not path.exists():
            continue
        for line_no, line in enumerate(text_lines(path), 1):
            if not STALE_RANDOM_VECTOR_RE.search(line):
                continue
            if not is_doc and STALE_RANDOM_VECTOR_NEGATED_RE.search(line):
                continue
            if is_doc and (
                HISTORICAL_CONTEXT.search(line) or STALE_RANDOM_VECTOR_NEGATED_RE.search(line)
            ):
                continue
            where = path.relative_to(root) if root in path.parents or path.parent == root else path
            errors.append(
                f"stale embedding fallback semantics: {where}:{line_no} claims a "
                f"random-vector fallback — response cache is fail-closed "
                f"(embedding unavailable -> skip L2, no random vector)"
            )


def check_latency_absolutes(docs: list[Path], errors: list[str], root: Path = ROOT) -> None:
    """Guard Q: current-truth/active docs must not state latency absolutes
    (零延迟/亚毫秒/<10ms/…) without a same-line benchmark/estimate/historical
    qualifier. In-process mechanism descriptions (no numbers) stay allowed."""

    for path in docs:
        rel = path.relative_to(root)
        if is_decision_doc(rel):
            continue  # ADR bodies are frozen decision records (status line rules)
        for line_no, line in enumerate(text_lines(path), 1):
            hit = LATENCY_ABSOLUTE_RE.search(line)
            if not hit:
                continue
            if LATENCY_ALLOWED_RE.search(line):
                continue
            errors.append(
                f"unsupported latency absolute ({hit.group(0)}) in {rel}:{line_no} "
                f"— state the mechanism (skip Router/Agent/LLM) instead of an "
                f"unmeasured latency number, or bind it to a benchmark/historical "
                f"artifact"
            )


def check_production_claims(docs: list[Path], errors: list[str], root: Path = ROOT) -> None:
    """Guard R: production-grade status claims are not allowed as current
    facts while provider/production evidence is NOT_VERIFIED. Design-oriented
    framing (生产化/面向生产/生产级要求) and disclaimers stay allowed;
    changelog/version-table rows are historical."""

    for path in docs:
        rel = path.relative_to(root)
        if is_decision_doc(rel):
            continue  # ADR bodies are frozen decision records (status line rules)
        for line_no, line in enumerate(text_lines(path), 1):
            if not PRODUCTION_CLAIM_RE.search(line):
                continue
            if VERSION_TABLE_ROW_RE.match(line.strip()) or PRODUCTION_ALLOWED_RE.search(line):
                continue
            errors.append(
                f"unsupported production-grade claim in {rel}:{line_no} — "
                f"production validation evidence is NOT_VERIFIED; use "
                f"production-oriented framing (生产化架构/生产工程化设计) or a "
                f"disclaimer instead"
            )


# ---- Lifecycle vocabulary: one canonical taxonomy (docs/README.md).
# Retired labels may only appear as explicitly-explained aliases, never as an
# independent lifecycle marker. Emoji-anchored so prose mentions don't trip.
RETIRED_LIFECYCLE_RE = re.compile(r"(?:🟢\s*Active|🔵\s*Stable|🟠\s*Disposable|🟡\s*Snapshot)")

# ===========================================================================
# Human-in-the-loop (HITL) + canonical AgentRun state-machine drift guards.
#
# Why these exist: the HITL governance boundary is only credible if the docs
# cannot drift away from the code in either direction. Each guard *derives*
# truth from code/config and then forbids the contradicting CURRENT wording:
#   1. `WAITING_APPROVAL` is a real non-terminal state — a CURRENT doc that
#      renders the canonical state machine must not omit it (the pre-#29 drift:
#      `PENDING → QUEUED → RUNNING → SUCCEEDED | FAILED | RETRYING` + a
#      separate paragraph "and also WAITING_APPROVAL").
#   2. `HITL_ENABLED`'s documented default must equal core/config.py's
#      AST-extracted fallback (a doc claiming `true` would overstate coverage).
#   3. `/api/chat` has no run context, therefore NO durable HITL coverage. A
#      doc may not advertise the fast path as HITL-protected.
#   4. Real ERP writes remain NOT_VERIFIED; no CURRENT doc may claim otherwise.
#   5. If the approval router is wired into the app, the approval endpoints
#      must exist in docs/openapi.json and be listed in the API reference.
#   6. OpenAPI path/operation counts must not be hand-written anywhere; the
#      two generator-bound docs (current-state.md, api-reference.md) are the
#      only places a number may appear, and both are machine-checked.
# ===========================================================================

#: Docs allowed to carry a generated OpenAPI count. Both are already bound to a
#: generator: current-state.md via `scripts/project_facts.py --check`, and
#: api-reference.md via the `<!-- openapi-surface: ... -->` anchor (rule X).
OPENAPI_COUNT_ANCHOR_DOCS = frozenset(
    {"docs/reference/current-state.md", "docs/reference/api-reference.md"}
)

# Any hand-written OpenAPI count in an active doc: "58 个 HTTP 路径",
# "= 58 paths", "app.openapi() = 58", "操作数 60", "openapi_path_count = 62".
HANDWRITTEN_OPENAPI_COUNT_RES = (
    re.compile(r"\d+\s*个\s*HTTP\s*路径"),
    re.compile(r"\d+\s*paths?\b"),
    re.compile(r"\bpaths\s*[=:：]\s*\d+"),
    re.compile(r"\boperations?\s*[=:：]\s*\d+"),
    re.compile(r"HTTP\s*路径数?/操作数?[^\n]{0,20}?当前\s*\d+"),
    re.compile(r"操作数\s*[:=：]?\s*\d+"),
    re.compile(r"`?app\.openapi\(\)`?\s*(?:当前)?\s*(?:=|为|:|：)?\s*\d+"),
    re.compile(r"openapi_path_count\s*(?:=|为|:|：)\s*\d+"),
    re.compile(r"\d+\s*个\s*(?:页面路径|API\s*路径|OpenAPI\s*路径)"),
)
# Lines that explicitly delegate the number to a generator/command are allowed.
# Each alternative must be an unambiguous delegation phrase: a bare 快照/生成 is
# not enough, otherwise "重新生成：58 个 HTTP 路径" would slip through.
OPENAPI_COUNT_DELEGATION_RE = re.compile(
    r"输出为准|以命令输出|生成器输出|不要手工|不得手工|不手写|不写入|"
    r"快照由\s*`?scripts/generate_openapi\.py`?\s*生成|"
    r"snapshot generated by scripts/generate_openapi\.py|"
    r"scripts/generate_openapi\.py|scripts/project_facts\.py|openapi-check|"
    r"openapi-surface"
)
# NOTE: the bare token `openapi_path_count` is deliberately NOT a delegation
# phrase — "openapi_path_count = 62" is itself a hand-written count.

#: A CURRENT doc line that draws the canonical AgentRun state machine. The
#: guard only fires on an actual state diagram/chain, not on incidental prose.
RUN_STATE_CHAIN_RE = re.compile(
    r"PENDING\s*(?:[-─—>→|]|-->|→)+\s*QUEUED",
)
#: WAITING_APPROVAL mentioned anywhere on the same line (the unified model
#: keeps the chain and the non-terminal note together).
WAITING_APPROVAL_TOKEN = "WAITING_APPROVAL"

#: `HITL_ENABLED` documented defaults. Matched as `HITL_ENABLED` ... default value.
HITL_ENABLED_DEFAULT_RE = re.compile(
    r"HITL_ENABLED`?\s*\|\s*`?(true|false)`?"  # markdown table row
    r"|HITL_ENABLED`?\s*(?:默认|default)[^\n]{0,12}?`?(true|false)`?",
    re.IGNORECASE,
)

#: Claiming the fast path is covered by the durable HITL boundary. The fast
#: path has no run context (`should_propose_approval` returns False when
#: `get_current_run_id()` is empty), so such a claim is factually false.
HITL_FASTPATH_CLAIM_RES = (
    # "/api/chat 快路径受 HITL 保护" and friends
    re.compile(
        r"`?/api/chat`?[^\n]{0,40}?(?:受|被|纳入|已纳入|覆盖)[^\n]{0,20}?"
        r"(?:HITL|人工审批|审批闸门|human.?in.?the.?loop)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:HITL|人工审批|审批闸门|human.?in.?the.?loop)[^\n]{0,40}?"
        r"(?:覆盖|保护|包含|涵盖)[^\n]{0,30}?`?/api/chat`?",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:`?/api/chat`?[^\n]{0,40}?(?:HITL|人工审批)[^\n]{0,30}?(?:已验证|已覆盖))",
        re.IGNORECASE,
    ),
)
# Explicit disclaimers about the fast path are the desired documentation.
# Deliberately an *exclusion* vocabulary (不在/不受/未覆盖/无 run 上下文/…) and
# not a bare mention of the fast path: "快路径受审批闸门保护" is a false
# negative if merely naming the path clears the guard.
HITL_FASTPATH_DISCLAIMER_RE = re.compile(
    r"不在|不覆盖|不受|不包含|不纳入|没有|无\s*run\s*上下文|未覆盖|不宣称|"
    r"不得宣称|无法宣称|由部署形态决定|NOT_VERIFIED|不在.*边界|边界内",
    re.IGNORECASE,
)

#: Real ERP write operations. Evidence is NOT_VERIFIED (no enterprise staging).
REAL_ERP_WRITE_RE = re.compile(
    r"真实\s*ERP\s*写(?:操作|入)|真实\s*ERP\s*(?:写操作|写入)|" r"real\s+ERP\s+write",
    re.IGNORECASE,
)
#: A VERIFIED claim on the same line. NOT_VERIFIED / 未验证 / 未实测 etc. clear it.
ERP_VERIFIED_CLAIM_RE = re.compile(
    r"(?<![A-Z_])(?:已验证|已实测|已验证通过|验证通过|VERIFIED)(?![A-Z_])",
    re.IGNORECASE,
)
# An explicit exclusion also clears it: a line may legitimately claim VERIFIED
# for a *different* capability while stating it is "**not** real ERP writes".
ERP_DISCLAIMER_RE = re.compile(
    r"NOT_VERIFIED|NOT_MEASURED|未验证|未实测|未覆盖|尚未|暂无|无企业|"
    r"没有真实|尚无|待验证|不是|非真实|"
    r"\bnot\b\s*\**\s*real\s+ERP|never\s+(?:report|claim|state)[^\n]{0,40}real\s+ERP|"
    r"非\s*真实\s*ERP"
)

#: Phrasings that assert a tool side effect is executed exactly once.
#:
#: What the ledger actually guarantees is narrower: it prevents **this repository**
#: from initiating the same ``operation_key`` twice. End-to-end exactly-once
#: additionally requires the downstream system to honour the same idempotency key
#: — the canonical statement of that boundary is ``docs/design/agent-runtime.md``
#: §7 and ``CLAUDE.md``. Attaching "exactly once" to the side effect itself is the
#: over-claim this guard exists to block, in either language.
#:
#: Deliberately a denylist of *shapes* rather than a proximity heuristic: a
#: "look for a hedge within N lines" rule produces false positives on the very
#: documents that state the boundary correctly (``agent-runtime.md`` §7 quotes
#: the phrase in order to deny it), and a CI guard that cries wolf gets disabled.
EXACTLY_ONCE_OVERCLAIM_RES = (
    # 副作用 … 恰好一次 / 恰好一次 … 副作用（双向，覆盖 "副作用恰好一次"、
    # "副作用必须恰好一次"、"恰好一次**副作用"）
    re.compile(r"副作用[^。；\n]{0,24}恰好一次"),
    re.compile(r"恰好一次[^。；\n]{0,24}副作用"),
    # 具体写操作对象 + 恰好一次（退款/改单/扣款/写入）
    re.compile(r"(?:退款|改单|扣款|写入)[^。；\n]{0,20}恰好一次"),
    # "保证/确保 … 恰好一次"：把 ledger 说成端到端保证
    re.compile(r"(?:保证|确保)[^。；\n]{0,20}恰好一次"),
    # 结论式 "→ 恰好一次"：没有主语，但正是本仓旧文档用来收尾的形状
    re.compile(r"(?:→|=>)\s*\**恰好一次"),
    # English
    re.compile(
        r"side[\s\-]?effects?[^.\n]{0,40}(?:remain|stay|are|is|via|guarantee\w*)\s*exactly[\s\-]?once",
        re.IGNORECASE,
    ),
    re.compile(r"exactly[\s\-]?once[^.\n]{0,30}(?:refund|charge|side[\s\-]?effect)", re.IGNORECASE),
)


def check_exactly_once_claim_scope(docs: list[Path], errors: list[str], root: Path = ROOT) -> None:
    """No active document may claim tool side effects are exactly-once.

    A local idempotency ledger is not an end-to-end delivery guarantee: if the
    downstream system applied the write and this process died before
    ``mark_succeeded``, the lease takeover re-issues it. Claiming otherwise
    invites operators to treat a replayed refund as safe.
    """
    for path in docs:
        for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            for pattern in EXACTLY_ONCE_OVERCLAIM_RES:
                if pattern.search(line):
                    errors.append(
                        f"exactly-once over-claim for tool side effects in "
                        f"{path.relative_to(root)}:{line_no} — the local ledger "
                        f"prevents this repo from initiating the same operation_key twice, "
                        f"but end-to-end exactly-once is NOT PROVIDED (the downstream "
                        f"must honour the same idempotency key); see "
                        f"docs/design/agent-runtime.md §7 for the canonical wording: "
                        f"{line.strip()[:120]}"
                    )
                    break


#: Approval surface that must exist when the approval router is wired in.
HITL_APPROVAL_PATHS = (
    "/api/approvals",
    "/api/approvals/{approval_id}",
    "/api/approvals/{approval_id}/decision",
    "/api/approvals/by-run/{run_id}",
)
APPROVAL_ROUTER_MODULE = "api/routes/approvals.py"
APPROVAL_ROUTER_MOUNT_RE = re.compile(r"include_router\s*\(\s*approvals_router\b")
API_REFERENCE_DOC_RELPATH = "docs/reference/api-reference.md"


# ---- Guard: the side-effect ledger's operation_key recommendation + commit fencing.
#
# `tool_call_id` is generated by the LLM, so it is NOT stable across node replay.
# `run_id + ":" + tool_call_id` therefore produced a NEW operation_key for the same
# logical write after a crash/replay: the unique constraint saw no duplicate and the
# side effect executed twice (real reproduction:
# tests/integration/runtime/test_side_effect_replay_identity_pg.py). The current
# recommendation is the replay-stable key. This guard stops the old design from
# silently becoming the recommendation again, and pins the atomic-commit design so a
# future edit cannot quietly reintroduce the "SELECT + UPDATE BY PRIMARY KEY" race
# that let a stale owner overwrite a new owner's ledger row.
#: Lines recommending ``run_id:tool_call_id`` as THE operation_key.
STALE_OPERATION_KEY_RES = (
    re.compile(r"operation_key\s*(?:=|为|：|:)\s*`?run_id\s*[+:]\s*tool_call_id"),
    re.compile(r"幂等键(?!.*重放稳定).{0,12}`?run_id\s*[+:]\s*tool_call_id"),
    re.compile(r"idempotency_key\s*(?:=|为|：|:)\s*`?run_id\s*[+:]\s*tool_call_id"),
    re.compile(r"run_id\s*\+\s*[`\"']?\s*:\s*[`\"']?\s*\+\s*tool_call_id"),
)
#: Same-line allowance: the line must frame itself as historical/superseded.
OPERATION_KEY_HISTORICAL_RE = HISTORICAL_CONTEXT
#: The current recommendation, in code and docs.
REPLAY_STABLE_KEY_SYMBOL = "build_replay_stable_operation_key"
#: Side-effect ledger source that must implement the fenced commit.
SIDE_EFFECTS_MODULE = "runtime/side_effects.py"
#: Atomic terminal-state commit: the WHERE clause must carry ownership + status +
#: lease predicates. A `select()`-then-mutate `mark_*` is the defect being guarded.
SIDEEFFECT_COMMIT_FENCING_RE = re.compile(
    r"ToolSideEffect\.claim_owner\s*==\s*owner",
)
SIDEEFFECT_COMMIT_UNSAFE_RE = re.compile(
    r"def\s+mark_(?:succeeded|failed)\b[\s\S]{0,1600}?select\s*\(\s*ToolSideEffect\s*\)",
)


def check_side_effect_operation_key_recommendation(
    docs: list[Path], errors: list[str], root: Path = ROOT
) -> None:
    """No CURRENT doc may recommend ``run_id:tool_call_id`` as the operation_key.

    Also pins the replay-stable recommendation and the atomic-commit shape in
    ``runtime/side_effects.py`` so the two drift in the same direction: fixing the
    docs while the code keeps the unstable key (or vice versa) must fail CI.
    """
    for path in docs:
        for line_no, line in enumerate(text_lines(path), 1):
            if not any(rx.search(line) for rx in STALE_OPERATION_KEY_RES):
                continue
            if OPERATION_KEY_HISTORICAL_RE.search(line):
                continue
            errors.append(
                f"stale operation_key recommendation in "
                f"{path.relative_to(root)}:{line_no} — `tool_call_id` is LLM-generated and "
                f"NOT stable across node replay, so `run_id:tool_call_id` gives the same logical "
                f"write a NEW key after a crash/replay and the side effect runs twice (real PG "
                f"repro: tests/integration/runtime/test_side_effect_replay_identity_pg.py). "
                f"Recommend `{REPLAY_STABLE_KEY_SYMBOL}()` (HITL stays "
                f"`run_id:approval:{{approval_id}}`), or frame the line as historical: "
                f"{line.strip()[:120]}"
            )

    module = root / SIDE_EFFECTS_MODULE
    if not module.exists():
        errors.append(
            f"missing {SIDE_EFFECTS_MODULE} — the side-effect ledger module the "
            f"operation_key / commit-fencing guards bind to was not found"
        )
        return
    source = module.read_text(encoding="utf-8", errors="replace")
    if REPLAY_STABLE_KEY_SYMBOL not in source:
        errors.append(
            f"{SIDE_EFFECTS_MODULE} no longer defines `{REPLAY_STABLE_KEY_SYMBOL}` — docs "
            f"recommend it as the replay-stable operation_key; keep the definition in sync"
        )
    if not SIDEEFFECT_COMMIT_FENCING_RE.search(source):
        errors.append(
            f"{SIDE_EFFECTS_MODULE} lost the ownership predicate on the terminal-state "
            f"commit (`ToolSideEffect.claim_owner == owner` inside the conditional UPDATE). "
            f"Without it a stale owner can overwrite the new owner's ledger row "
            f"(real PG repro: "
            f"tests/integration/runtime/test_side_effect_commit_fencing_pg.py)"
        )
    if SIDEEFFECT_COMMIT_UNSAFE_RE.search(source):
        errors.append(
            f"{SIDE_EFFECTS_MODULE} reintroduced the SELECT-then-mutate terminal-state commit. "
            f"`ToolSideEffect` has no `version_id_col`, so the ORM flush emits "
            f"`UPDATE ... WHERE id = :pk` — the ownership check happens in a different "
            f"statement and the window is real. Commit with one conditional UPDATE instead "
            f"(see `SideEffectStore._commit_terminal_state`)"
        )


#: Reconciler metrics that must be covered by a wired alert rule (not just exposed).
RECONCILE_ALERT_REQUIRED_METRICS = (
    "agent_reconcile_last_success_timestamp_seconds",
    "agent_reconcile_scan_total",
)
ALERT_RULES_FILE = Path("monitoring/alert_rules.yml")
#: Docs that may describe the reconciler alerting state.
RECONCILE_ALERT_DOCS = ("docs/reference/runtime-state-convergence.md",)
#: A doc claiming the metrics are exposed but NOT alerted on, while a rule exists.
UNWIRED_RECONCILE_ALERT_RE = re.compile(
    r"(?:尚未|还没|未|没有)接入告警|尚未接入告警规则|只能通过查询\s*指标|"
    r"(?:not|no)\s+(?:yet\s+)?wired\s+(?:up\s+)?(?:to|into)\s+(?:any\s+|the\s+)?alerts?",
    re.IGNORECASE,
)


def check_reconciler_alert_wiring_drift(
    docs: list[Path], errors: list[str], root: Path = ROOT
) -> None:
    """The reconciler-alert state must agree with ``monitoring/alert_rules.yml``.

    The doc used to claim ``agent_reconcile_*`` was "exposed but not wired to any
    alert rule" long after the rules landed. A stale gap claim hides a real
    monitoring hole from the operator reading the runbook, so bind the claim to the
    rule file instead of trusting prose.
    """
    rules_path = root / ALERT_RULES_FILE
    if not rules_path.exists():
        errors.append(f"missing {ALERT_RULES_FILE} — cannot verify reconciler alert wiring")
        return
    rules_text = rules_path.read_text(encoding="utf-8", errors="replace")
    missing = [m for m in RECONCILE_ALERT_REQUIRED_METRICS if m not in rules_text]
    if missing:
        errors.append(
            f"{ALERT_RULES_FILE} no longer references {missing} — docs describe the "
            f"reconciler alerting as wired; the rule file must keep these metrics covered"
        )
        return

    for path in docs:
        rel = str(path.relative_to(root)).replace("\\", "/")
        if rel not in RECONCILE_ALERT_DOCS:
            continue
        for line_no, line in enumerate(text_lines(path), 1):
            if not UNWIRED_RECONCILE_ALERT_RE.search(line):
                continue
            if HISTORICAL_CONTEXT.search(line):
                continue
            errors.append(
                f"reconciler alert wiring drift in {rel}:{line_no} — the line says "
                f"`agent_reconcile_*` is not wired to alert rules, but {ALERT_RULES_FILE} "
                f"defines AgentReconcileStalled / AgentReconcileScanFailing over "
                f"{list(RECONCILE_ALERT_REQUIRED_METRICS)}. Update the claim, or frame the "
                f"line as historical: {line.strip()[:120]}"
            )


def check_openapi_counts_are_generated(
    docs: list[Path], errors: list[str], root: Path = ROOT
) -> None:
    """No CURRENT doc may hand-write an OpenAPI path/operation count.

    A hardcoded count is a second source of truth that silently rots: the
    pre-#29 tree carried "58 个 HTTP 路径" in three documents while the real
    surface was already 62. Two docs may carry the number, and both are bound
    to a generator (project_facts --check / the openapi-surface anchor);
    everything else must delegate to the command output.
    """
    for path in docs:
        rel = str(path.relative_to(root)).replace("\\", "/")
        if rel in OPENAPI_COUNT_ANCHOR_DOCS:
            continue
        for line_no, line in enumerate(text_lines(path), 1):
            if not any(rx.search(line) for rx in HANDWRITTEN_OPENAPI_COUNT_RES):
                continue
            if OPENAPI_COUNT_DELEGATION_RE.search(line):
                continue
            errors.append(
                f"hand-written OpenAPI count in {rel}:{line_no} — HTTP 路径/操作数会随端点"
                f"增删漂移；改为引用 `python3 scripts/project_facts.py` 的 "
                f"openapi_path_count 或 `make openapi-check` 的输出"
            )


def _canonical_run_states_from_code(root: Path) -> set[str] | None:
    """Extract AgentRun status names from runtime/statuses.py source.

    Parsed rather than imported so the guard stays a source audit: if the
    enum is renamed, the returned set changes with it.
    """
    statuses = root / "runtime/statuses.py"
    if not statuses.exists():
        return None
    try:
        tree = ast.parse(statuses.read_text(encoding="utf-8"))
    except SyntaxError:
        return None
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "RunStatus":
            return {
                target.id
                for item in node.body
                if isinstance(item, ast.Assign)
                for target in item.targets
                if isinstance(target, ast.Name)
            }
    return None


def check_run_state_machine_completeness(
    docs: list[Path], errors: list[str], root: Path = ROOT
) -> None:
    """A CURRENT doc that draws the AgentRun state chain must include
    WAITING_APPROVAL on that same line/block.

    Omitting it while separately explaining it produced a genuinely ambiguous
    "canonical" state machine — the exact drift this guard closes.
    """
    if not (root / "runtime/statuses.py").exists():
        return
    code_states = _canonical_run_states_from_code(root)
    if not code_states or "WAITING_APPROVAL" not in code_states:
        return
    for path in docs:
        rel = path.relative_to(root)
        lines = text_lines(path)
        for line_no, line in enumerate(lines, 1):
            if not RUN_STATE_CHAIN_RE.search(line):
                continue
            # The chain may wrap onto following lines inside a fenced block;
            # treat the fenced block containing the chain as one unit.
            block = line
            fence = "```" in line
            if fence:
                start = line_no
                end = start
                for offset, candidate in enumerate(lines[start:], start + 1):
                    if "```" in candidate and offset > start:
                        end = offset
                        break
                    block += "\n" + candidate
                else:
                    end = len(lines)
                window = "\n".join(lines[start:end])
            else:
                window = block
            if WAITING_APPROVAL_TOKEN in window:
                continue
            errors.append(
                f"AgentRun state machine in {rel}:{line_no} omits {WAITING_APPROVAL_TOKEN} — "
                f"runtime/statuses.py defines it as a non-terminal state "
                f"(RUNNING -> WAITING_APPROVAL -> RUNNING); render one unified, "
                f"unambiguous state model instead of describing it separately"
            )


def check_hitl_enabled_default(docs: list[Path], errors: list[str], root: Path = ROOT) -> None:
    """`HITL_ENABLED`'s documented default must equal core/config.py's fallback.

    The fallback is read with the shared AST extractor (``config_fallback``),
    the same one ``scripts/project_facts.py`` uses, so `.env` overrides cannot
    mask a drift and there is no second parser to keep in sync. That extractor
    also understands the boolean-flag idiom
    ``os.getenv("HITL_ENABLED", "false").lower() == "true"``, which a plain
    ``os.getenv`` scan would silently skip.
    """
    from config_fallback import extract_fallback_defaults

    hitl_default = extract_fallback_defaults(root / "core/config.py").get("HITL_ENABLED")
    if hitl_default is None:
        return  # knob not wired to a static env fallback: nothing to claim
    for path in docs:
        rel = path.relative_to(root)
        for line_no, line in enumerate(text_lines(path), 1):
            match = HITL_ENABLED_DEFAULT_RE.search(line)
            if not match:
                continue
            documented = (match.group(1) or match.group(2) or "").strip().lower()
            if documented and documented != hitl_default:
                errors.append(
                    f"HITL_ENABLED default drift in {rel}:{line_no} — doc renders "
                    f"`{documented}` but core/config.py's fallback is `{hitl_default}`"
                )


def check_hitl_fastpath_not_claimed(docs: list[Path], errors: list[str], root: Path = ROOT) -> None:
    """`/api/chat` fast path must never be advertised as HITL-protected.

    `core/hitl/gate.py::should_propose_approval` gates on
    `get_current_run_id()`; the realtime fast path has no run context, so
    HIGH-risk tools execute there without a durable approval record. Claiming
    coverage would be a false governance claim.
    """
    for path in docs:
        rel = path.relative_to(root)
        for line_no, line in enumerate(text_lines(path), 1):
            if not any(rx.search(line) for rx in HITL_FASTPATH_CLAIM_RES):
                continue
            if HITL_FASTPATH_DISCLAIMER_RE.search(line):
                continue
            errors.append(
                f"unsupported durable-HITL coverage claim for the fast path in "
                f"{rel}:{line_no} — `/api/chat` has no run context, so it is NOT inside "
                f"the durable HITL boundary (only `POST /api/runs` is); state the "
                f"boundary explicitly instead of claiming coverage"
            )


def check_real_erp_write_not_verified(
    docs: list[Path], errors: list[str], root: Path = ROOT
) -> None:
    """Real ERP write operations stay NOT_VERIFIED.

    There is no enterprise staging environment, so no artifact can support a
    VERIFIED claim for a real ERP write. Verification runs against
    deterministic staging tools, which is a different claim.
    """
    for path in docs:
        rel = path.relative_to(root)
        for line_no, line in enumerate(text_lines(path), 1):
            if not REAL_ERP_WRITE_RE.search(line):
                continue
            if ERP_DISCLAIMER_RE.search(line):
                continue
            if not ERP_VERIFIED_CLAIM_RE.search(line):
                continue
            errors.append(
                f"unsupported VERIFIED claim for real ERP writes in {rel}:{line_no} — "
                f"no enterprise staging artifact exists; keep it NOT_VERIFIED and "
                f"point at the deterministic staging tools for the verified part"
            )


def check_approval_surface_present(errors: list[str], root: Path = ROOT) -> None:
    """If the approval router is wired into the app, its endpoints must exist
    in docs/openapi.json and be reachable from the API reference."""
    router = root / APPROVAL_ROUTER_MODULE
    app_module = root / "api/app.py"
    if not router.exists() or not app_module.exists():
        return
    # "Mounted" means an actual router registration, not merely an import.
    if not APPROVAL_ROUTER_MOUNT_RE.search(
        app_module.read_text(encoding="utf-8", errors="replace")
    ):
        return  # router not mounted: nothing to advertise
    snapshot = root / "docs/openapi.json"
    if not snapshot.exists():
        errors.append("docs/openapi.json missing (run scripts/generate_openapi.py)")
        return
    try:
        paths = json.loads(snapshot.read_text(encoding="utf-8")).get("paths", {})
    except json.JSONDecodeError as exc:
        errors.append(f"docs/openapi.json is not valid JSON: {exc}")
        return
    for path in HITL_APPROVAL_PATHS:
        if path not in paths:
            errors.append(
                f"approval endpoint `{path}` missing from docs/openapi.json while "
                f"{APPROVAL_ROUTER_MODULE} is mounted — regenerate with "
                f"`python3 scripts/generate_openapi.py`"
            )
    api_ref = root / API_REFERENCE_DOC_RELPATH
    if not api_ref.exists():
        errors.append(f"API reference missing: {API_REFERENCE_DOC_RELPATH}")
        return
    api_ref_text = api_ref.read_text(encoding="utf-8", errors="replace")
    if "/api/approvals" not in api_ref_text:
        errors.append(
            f"{API_REFERENCE_DOC_RELPATH} does not mention /api/approvals while the "
            f"approval router is mounted — document the approval surface"
        )


# ---- Guard AG: MCP main-state drift (issue #103). tools/mcp_adapter.py is on
# main via PR #61/#64, so an active CURRENT doc must not describe MCP as absent
# from main. The pre-#61 decision may still be preserved with explicit
# historical framing (PR #42/#43, "early version", "was closed", ...).
MCP_ADAPTER_RELPATH = "tools/mcp_adapter.py"
MCP_ABSENT_CLAIM_RE = re.compile(
    r"(?:MCP|mcp)[^\n]{0,60}"
    r"(?:NOT_IMPLEMENTED|未实现|未合并|尚未合并|尚未\s*merge|未\s*merge|"
    r"不在\s*`?main`?|不存在于\s*`?main`?|未进入(?:当前)?主线|未落地|"
    r"not\s+(?:on|in)\s+main|not\s+merged)",
    re.IGNORECASE,
)
MCP_HISTORICAL_RE = re.compile(
    r"历史|historical|曾经|曾|当时|早期|older|previous|previously|closed|"
    r"superseded|archive|已归档|PR\s*#42|PR\s*#43|#42|#43|2026-0",
    re.IGNORECASE,
)


def check_mcp_main_state_drift(docs: list[Path], errors: list[str], root: Path = ROOT) -> None:
    """Guard AG: while `tools/mcp_adapter.py` exists, an active CURRENT doc must
    not claim MCP is absent from main. Historical framing is preserved."""
    if not (root / MCP_ADAPTER_RELPATH).exists():
        return
    for path in docs:
        rel = path.relative_to(root)
        for line_no, line in enumerate(text_lines(path), 1):
            if not MCP_ABSENT_CLAIM_RE.search(line):
                continue
            if MCP_HISTORICAL_RE.search(line):
                continue
            errors.append(
                f"MCP main-state drift: {rel}:{line_no} says MCP is absent from main "
                f"while {MCP_ADAPTER_RELPATH} is present (PR #61/#64) — frame the "
                f"pre-#61 decision as historical instead"
            )


# ---- Guard AH: RAG current-blocker drift (issue #103). The 2026-10-02 provider
# HTTP 401 preflight is historical evidence; presenting it as the definitive
# CURRENT RAG blocker is drift. Historical artifacts, schema examples and the
# Issue #99 dataset-defect framing stay allowed.
RAG_PROVIDER_AUTH_RE = re.compile(
    r"401|EMBEDDING_PROVIDER_AUTH|RERANKER_PROVIDER_AUTH|PROVIDER_AUTH|"
    r"provider\s*(?:认证|auth|authentication)",
    re.IGNORECASE,
)
RAG_BLOCKER_RE = re.compile(r"阻塞|blocker|blocked|根因|root\s*cause|primary|root\s*blocker")
RAG_CURRENT_MARKER_RE = re.compile(r"当前|current|正式|最新|today|now")
RAG_BLOCKER_HISTORICAL_RE = re.compile(
    r"历史|historical|preflight|artifact|该次|当次|复盘|留档|当时|早期|曾|"
    r"older|previous|was|schema|示例|example|2026-10-0|issue\s*#99|#99|"
    r"dataset|数据集|gold|provenance|不可测|unmeasurable",
    re.IGNORECASE,
)
RAG_CONTEXT_RE = re.compile(r"RAG|检索|评测|649|embedding|recall|mrr|ndcg", re.IGNORECASE)


def check_rag_current_blocker_drift(docs: list[Path], errors: list[str], root: Path = ROOT) -> None:
    """Guard AH: an active CURRENT doc must not assert provider authentication /
    HTTP 401 as the definitive CURRENT RAG blocker. Historical artifact wording,
    schema examples and the Issue #99 dataset-defect framing stay allowed."""
    for path in docs:
        rel = path.relative_to(root)
        for line_no, line in enumerate(text_lines(path), 1):
            if not RAG_CONTEXT_RE.search(line):
                continue
            if not RAG_PROVIDER_AUTH_RE.search(line):
                continue
            if not RAG_BLOCKER_RE.search(line):
                continue
            if not RAG_CURRENT_MARKER_RE.search(line):
                continue
            if RAG_BLOCKER_HISTORICAL_RE.search(line):
                continue
            errors.append(
                f"RAG current-blocker drift: {rel}:{line_no} presents provider auth / "
                f"HTTP 401 as the definitive current RAG blocker — the 2026-10-02 401 "
                f"is historical preflight evidence and the current blocker is a dataset "
                f"defect (Issue #99); keep the historical framing explicit or point at "
                f"docs/reference/rag-gold-label-provenance.md"
            )


# ---- Guard AI: stale RAG "blocker unresolved / #99 still pending" drift.
# Guard AH stops provider 401 from being re-promoted to the CURRENT blocker.
# This guard stops the older, now-superseded framing that the RAG blocker is
# still UNRESOLVED, or that the #99 gold-label provenance audit still needs to
# happen / has not been reproduced on main. The #99 static audit is complete on
# current main (#105) and the current blocker is the DATASET_DEFECT it found.
# Historical snapshots (docs/reports/**, docs/archive/**) are out of scope by
# construction; explicitly historical lines stay allowed.
RAG_STALE_BLOCKER_UNRESOLVED_RE = re.compile(
    r"(?:root\s*blocker|primary\s*blocker|根因|blocker)\s*(?:[:：=]|\s)*"
    r"(?:unresolved|未解决|尚未确认|未确认|待确认|待定|unknown|unclear)",
    re.IGNORECASE,
)
RAG_STALE_ISSUE99_RE = re.compile(
    r"(?:issue\s*#?\s*|#\s*)99\b[^\n]{0,80}?"
    r"(?:尚未在[^\n]{0,10}?main|未在[^\n]{0,10}?main\s*复现|尚未复现|尚未审计|"
    r"待\s*审计|尚需审计|尚待审计|需要先审计|unmerged|"
    r"not\s+(?:yet\s+)?reproduc|needs?\s+(?:to\s+be\s+)?audit)",
    re.IGNORECASE,
)
RAG_STALE_BLOCKER_HISTORICAL_RE = re.compile(
    r"历史|historical|快照|snapshot|复盘|当次|该次|当时|曾经|早期|"
    r"已解决|已完成|\bcompleted\b|\bresolved\b|superseded|2026-10-0|artifact",
    re.IGNORECASE,
)


def check_rag_unresolved_blocker_drift(
    docs: list[Path], errors: list[str], root: Path = ROOT
) -> None:
    """Guard AI: an active CURRENT doc must not revive the superseded
    'RAG blocker unresolved / Issue #99 still pending or unreproduced' framing.
    The #99 gold-label provenance audit is complete on current main and the
    current blocker is the dataset defect it found; historical snapshots and
    explicitly historical lines stay allowed."""
    for path in docs:
        rel = path.relative_to(root)
        for line_no, line in enumerate(text_lines(path), 1):
            if not (
                RAG_STALE_BLOCKER_UNRESOLVED_RE.search(line) or RAG_STALE_ISSUE99_RE.search(line)
            ):
                continue
            if RAG_STALE_BLOCKER_HISTORICAL_RE.search(line):
                continue
            errors.append(
                f"RAG unresolved-blocker drift: {rel}:{line_no} revives the superseded "
                f"'blocker unresolved / Issue #99 pending' framing — the #99 gold-label "
                f"provenance audit is complete on current main (#105) and the current "
                f"blocker is the DATASET_DEFECT it found (shipped gold has no relevance "
                f"semantics); cite docs/reference/rag-gold-label-provenance.md"
            )


# ---- No accidental product-version promotion. Runtime VERSION is 6.3; a
# `v6.4`/`6.4` claim in an active doc (outside historical context) would be a
# release that was never made.
V64_CLAIM_RE = re.compile(r"\bv6\.4\b|\bversion\s*[:=]?\s*6\.4\b", re.IGNORECASE)
# Explicit "no v6.4 release" statements are the desired documentation, not a
# claim. The shapes below are matched against a *de-backticked* copy of the line
# (see `v64_claim_is_negated`): a document writes the version as inline code, so
# the literal text is ``no `v6.4` release`` and any regex demanding adjacency
# across the version token cannot see the negation.
V64_NEGATION_RE = re.compile(
    r"未声明|不再声明|不声明|不创建|不发布|不存在|未发布|尚未发布|已下架|"
    r"no\s+v6\.4|not\s+(?:a\s+)?release|"
    # "no <v6.4> release is declared / released / published"
    r"no\s+[\"']?v?6\.4[\"']?\s+release\s+(?:is\s+|has\s+been\s+)?"
    r"(?:declared|released|published)|"
    # "<v6.4> release does not exist / was never released"
    r"v?6\.4\s+release\s+(?:does\s+not\s+exist|was\s+never\s+(?:made|released))",
    re.IGNORECASE,
)
# A negation only excuses the version claim it is grammatically attached to.
# Without this bound, one "no v6.4 release" anywhere on a line would excuse a
# real "v6.4" claim on the same line — the guard must fail toward reporting.
V64_NEGATION_WINDOW_CHARS = 48


def check_lifecycle_vocabulary(docs: list[Path], errors: list[str], root: Path = ROOT) -> None:
    """Rule: canonical lifecycle taxonomy only (no Active/Stable/Disposable/Snapshot
    as independent lifecycle markers)."""
    for path in docs:
        rel = path.relative_to(root)
        for line_no, line in enumerate(text_lines(path), 1):
            if RETIRED_LIFECYCLE_RE.search(line):
                errors.append(
                    f"retired lifecycle label in {rel}:{line_no} — use the canonical "
                    f"taxonomy (CURRENT / DESIGN-ADR / RUNBOOK / EVIDENCE / "
                    f"HISTORICAL AUDIT / SUPERSEDED / ARCHIVE)"
                )


# --- Mermaid structural guard (GitHub must render every diagram) -----------
_MERMAID_FENCE_RE = re.compile(r"```mermaid[ \t]*\n(.*?)```", re.DOTALL)
_MERMAID_FLOW_HEADER_RE = re.compile(r"^\s*(?:flowchart|graph)\b")
# Any link operator that separates two nodes.
_MERMAID_LINK_RE = re.compile(r"-->|---|==>|-\.->|~~~|--o|--x|<-->|<--")
# Edge labels live between pipes; their text may contain brackets and must not
# be mistaken for a node declaration.
_MERMAID_EDGE_LABEL_RE = re.compile(r"\|[^|\n]*\|")
# Node label text is quoted; it may contain identifiers, brackets or calls
# (e.g. `execute_run(run_id)`) that must not be mistaken for declarations.
_MERMAID_QUOTED_RE = re.compile(r'"[^"\n]*"')
# `id` immediately followed by a shape opener. Covers [ ], ( ), { }, [[ ]],
# (( )), {{ }}, ([ ]) stadium and [( )] cylinder/node forms.
_MERMAID_NODE_DECL_RE = re.compile(
    r"(?:^|[\s(,;])([A-Za-z_][A-Za-z0-9_-]*)"
    r"(\[\(|\[\[|\[/|\[\\|\[|\(\(|\(\{|\(\[|\{\{|\(|\[|\{)"
)


def _mermaid_node_declaration_count(line: str) -> int:
    without_labels = _MERMAID_EDGE_LABEL_RE.sub("", line)
    without_labels = _MERMAID_QUOTED_RE.sub('""', without_labels)
    return len(_MERMAID_NODE_DECL_RE.findall(without_labels))


def check_mermaid_diagram_structure(docs: list[Path], errors: list[str], root: Path = ROOT) -> None:
    """Rule: every Mermaid node declaration sits on its own line.

    The historical rendering failure (README architecture diagram) was a
    same-line declaration — ``PA[ProductAgent] TA[TechAgent] ...`` — which the
    GitHub Mermaid parser rejects with "Unable to render rich display". We also
    flag a node declared inline on an edge (``A[x] --> B``) so diagrams stay in
    the one-declaration-per-line form known to render on GitHub.
    """
    skip_prefix = re.compile(r"(?:subgraph|end|direction|style|classDef|class|linkStyle)\b")
    for path in docs:
        rel = path.relative_to(root)
        text = path.read_text(encoding="utf-8", errors="replace")
        for block in _MERMAID_FENCE_RE.findall(text):
            lines = block.splitlines()
            if not lines or not _MERMAID_FLOW_HEADER_RE.match(lines[0]):
                continue
            for line in lines:
                stripped = line.strip()
                if not stripped or stripped.startswith("%%"):
                    continue
                if skip_prefix.match(stripped):
                    continue
                count = _mermaid_node_declaration_count(line)
                if count == 0:
                    continue
                if count >= 2 and not _MERMAID_LINK_RE.search(line):
                    errors.append(
                        f"illegal mermaid multi-node line in {rel}: declare each "
                        f"node on its own line — {stripped!r}"
                    )
                elif _MERMAID_LINK_RE.search(line):
                    errors.append(
                        f"mermaid node declared inline with an edge in {rel}: move "
                        f"the declaration to its own line — {stripped!r}"
                    )


def v64_claim_is_negated(line: str) -> bool:
    """True when every `v6.4` mention on `line` is grammatically negated.

    Two things the naive line-wide test got wrong (#80):

    - Markdown inline code hides the negation. ``no `v6.4` release is declared``
      puts a backtick between `no ` and the version, so `no\\s+v6\\.4` cannot
      match. Matching a de-backticked copy fixes it without loosening the claim
      rule itself.
    - A negation was allowed to excuse the whole line, so one disclaimer could
      launder a genuine claim in the same sentence. The negation must now sit
      within `V64_NEGATION_WINDOW_CHARS` of the claim it negates.
    """
    unquoted = line.replace("`", "")
    for match in V64_CLAIM_RE.finditer(line):
        lo = max(0, match.start() - V64_NEGATION_WINDOW_CHARS)
        hi = match.end() + V64_NEGATION_WINDOW_CHARS
        if not V64_NEGATION_RE.search(line[lo:hi]) and not V64_NEGATION_RE.search(unquoted[lo:hi]):
            return False
    return True


def check_no_v64_claim(docs: list[Path], errors: list[str], root: Path = ROOT) -> None:
    """Rule: no `v6.4` product-version claim (no such release exists)."""
    for path in docs:
        rel = path.relative_to(root)
        for line_no, line in enumerate(text_lines(path), 1):
            if not V64_CLAIM_RE.search(line):
                continue
            if HISTORICAL_CONTEXT.search(line) or v64_claim_is_negated(line):
                continue
            errors.append(
                f"accidental product-version claim `v6.4` in {rel}:{line_no} — the "
                f"current runtime version is 6.3; do not invent a release"
            )


# ===========================================================================
# Distributed Agent Runtime semantic-drift guards (v4).
#
# Truth priority: executable code first. Each guard below *derives* whether a
# capability exists from the repository filesystem/code, then forbids CURRENT
# documentation from describing that already-implemented capability as future
# work. Historical documents (bannered or in a historical directory) are out of
# scope by construction — `discover_docs` never returns them.
# ===========================================================================

# Capability -> (code markers proving it is IMPLEMENTED, proximity pattern that
# fires only when a "future/planned" marker is bound to the capability mention).
# A capability counts as implemented only when every marker file exists.
# The proximity window is deliberately tight: describing an implemented
# capability is fine, calling it future work is the drift we forbid.
#
# Marker set is intentionally explicit rather than a broad "future-ish" regex.
# Short markers like 待 / 尚未 match ordinary Chinese prose ("等待当前任务",
# "尚未投递到队列") and produced false positives on correct documentation, so
# only unambiguous roadmap phrasing is used.
_FUTURE_MARKER = r"未来|待实现|尚未实现|未实现|计划(?:中)?|下一阶段|将来(?:要|会)|有(?:望|待)实现"
RUNTIME_CAPABILITIES: dict[str, tuple[tuple[str, ...], re.Pattern[str]]] = {
    "celery_worker": (
        ("runtime/celery_app.py", "runtime/tasks.py", "runtime/dispatch.py"),
        re.compile(
            rf"(?:{_FUTURE_MARKER})[^。\n]{{0,40}}"
            rf"(?:Celery|celery|worker|Worker|队列)"
            rf"|(?:Celery|celery|worker|Worker|队列)[^。\n]{{0,40}}"
            rf"(?:{_FUTURE_MARKER})",
            re.IGNORECASE,
        ),
    ),
    "redis_distributed_lock": (
        (
            "core/concurrency/distributed_lock.py",
            "runtime/thread_lock.py",
            "core/concurrency/__init__.py",
        ),
        # The capability noun (lock / cross-process mutual exclusion) must be
        # adjacent to the future marker. A bare "多副本" is a topology mention,
        # not a claim that the lock is missing.
        re.compile(
            rf"(?:{_FUTURE_MARKER})[^。\n]{{0,40}}"
            rf"(?:分布式锁|跨进程(?:互斥|状态同步|锁)|distributed\s+lock|per-thread\s+(?:lock|锁))"
            rf"|(?:分布式锁|跨进程(?:互斥|状态同步|锁)|distributed\s+lock|per-thread\s+(?:lock|锁))"
            rf"[^。\n]{{0,40}}(?:{_FUTURE_MARKER})"
            rf"|(?:需要|要)用\s*Redis[^。\n]{{0,30}}跨进程"
            rf"|多\s*[Ww]orker[^。\n]{{0,20}}需要[^。\n]{{0,20}}Redis",
            re.IGNORECASE,
        ),
    ),
    "postgres_checkpointer": (
        ("core/checkpointer.py",),
        re.compile(
            rf"(?:{_FUTURE_MARKER})[^。\n]{{0,40}}"
            rf"(?:checkpoint|checkpointer|检查点|持久化)"
            rf"|(?:checkpoint|checkpointer|检查点|持久化)[^。\n]{{0,40}}"
            rf"(?:{_FUTURE_MARKER})"
            rf"|(?:future|future\s+work|not\s+yet\s+implemented|planned|to\s+be)\W{{0,30}}"
            rf"(?:persistent|durable)?\s*(?:checkpoint|checkpointer)",
            re.IGNORECASE,
        ),
    ),
}

# Line-level allowance: the line explicitly negates / historicizes the claim,
# records an evidence gap, or quotes someone else's future framing as something
# being corrected.
RUNTIME_NEGATION_RE = re.compile(
    r"不是未来|不再|已(?:经)?(?:实现|完成|落地|具备|实现|改)|已非|而非未来|"
    r"曾经(?:计划|打算)|原本(?:计划|打算)|"
    r"历史|Historical|historical|snapshot|快照|审计时|当时|基线|"
    r"没有(?:实现|做)|未(?:实现|完成)|改为|改成|修正|纠正|"
    r"尚未在真实|未在真实|尚未.{0,20}验证|不等同于生产|不等于生产|"
    r"假设|假想|设想场景|如果将来|即便将来|"
    r"反例|反面|错误(?:的)?(?:说法|示例)|不要说|不能说|不得(?:说|写)|"
    r"追问|反问|not\s+implemented|no\s+longer|never\s+implemented|"
    r"下一阶段设计",
    re.IGNORECASE,
)

# Multi-worker deployment claim -> the three invariants such a section MUST
# state. Scoping matters: a doc may mention "multi-replica" once inside a
# NOT_VERIFIED caveat without being a deployment guide. The guard is applied
# per section (heading-delimited), not per document, so a passing mention does
# not force every unrelated doc to become a deployment guide.
MULTI_WORKER_DEPLOY_RE = re.compile(
    r"GUNICORN_WORKERS\s*[>=]|gunicorn\s*(?:多|multi)[-_]?worker|"
    r"多\s*[Ww]orker|多副本|多实例|水平扩展|横向扩展|--scale\s+app|"
    r"multi-?worker|multiple\s+(?:workers|replicas|instances)|"
    r"跨进程(?:互斥|状态同步)",
    re.IGNORECASE,
)
# Guard Y is deliberately an explicit allowlist rather than pattern inference.
# "Does this sentence sound like deployment guidance?" is not decidable by
# regex and produced heavy false positives (narrative walkthroughs, API tables,
# ADRs about unrelated topics). Naming the deployment-facing CURRENT documents makes
# the requirement explicit, auditable, and impossible to evade by rewording.
# These are the docs an operator or new engineer reads to configure a deployment.
MULTI_WORKER_DEPLOY_DOCS: frozenset[str] = frozenset(
    {
        "README.md",
        "CLAUDE.md",
        "docs/reference/current-state.md",
        "docs/design/distributed-agent-runtime.md",
        "docs/design/agent-runtime.md",
        "docs/design/runtime-state-ownership.md",
        "docs/design/async-agent-worker-architecture.md",
        "docs/operations/production-operations-guide.md",
        "docs/operations/distributed-runtime-runbook.md",
        "docs/operations/e2e-verification-guide.md",
        "docs/checklists/quick-launch-checklist.md",
        "docs/checklists/production-readiness-checklist.md",
    }
)
MULTI_WORKER_REQUIRED_TERMS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "PostgreSQL checkpoint",
        re.compile(
            r"LANGGRAPH_CHECKPOINT_BACKEND\s*=?\s*postgres|"
            r"AsyncPostgresSaver|"
            r"checkpoint[^\n]{0,30}(?:postgres|postgresql)|"
            r"(?:postgres|postgresql)[^\n]{0,30}checkpoint",
            re.IGNORECASE,
        ),
    ),
    (
        "Redis session",
        re.compile(
            r"SESSION_STORAGE_BACKEND\s*=?\s*redis|"
            r"session[^\n]{0,30}(?:redis|Redis)|(?:redis|Redis)[^\n]{0,30}session",
            re.IGNORECASE,
        ),
    ),
    (
        "Redis thread lock",
        re.compile(
            r"AGENT_RUN_THREAD_LOCK|agent:thread-lock:|"
            r"(?:thread|线程)[^\n]{0,20}锁|锁[^\n]{0,20}(?:thread|线程)|分布式锁",
            re.IGNORECASE,
        ),
    ),
)
# Sections that only record an evidence gap ("multi-replica is NOT_VERIFIED")
# are not deployment guidance and must not be forced to restate the stack.
MULTI_WORKER_EXEMPT_RE = re.compile(
    r"HISTORICAL|historical|快照|历史|"
    r"NOT_VERIFIED|not\s+verified|未验证|未生产验证|不宣称|不得(?:说|写|声称)",
    re.IGNORECASE,
)
_HEADING_RE = re.compile(r"^(#{1,6})\s")

# Documents that MUST be reachable from the docs index, because they are the
# current authority for a shipped capability. (path, human reason)
REQUIRED_INDEX_ENTRIES: tuple[tuple[str, str], ...] = (
    ("docs/decisions/009-distributed-agent-runtime.md", "ADR: distributed Agent Runtime"),
    ("docs/design/agent-runtime.md", "distributed Agent Runtime design"),
    ("docs/design/distributed-agent-runtime.md", "distributed runtime reliability boundaries"),
    ("docs/design/runtime-state-ownership.md", "state ownership (checkpoint/session/cache/store)"),
    (
        "docs/design/async-agent-worker-architecture.md",
        "worker architecture (implemented vs design)",
    ),
    ("docs/operations/distributed-runtime-runbook.md", "distributed runtime runbook"),
    ("docs/evaluation/distributed-runtime-evidence.md", "runtime evidence boundary"),
)

# Machine-checkable anchor in docs/reference/api-reference.md. The numbers in
# that file must come from the generator, never from a human.
API_SURFACE_ANCHOR_RE = re.compile(
    r"<!--\s*openapi-surface:\s*paths=(\d+)\s+operations=(\d+)\s+api_operations=(\d+)\s*-->"
)
API_REFERENCE_DOC = "docs/reference/api-reference.md"
# Root-level markdown that is neither README nor CLAUDE.md would sit outside
# `discover_docs` and therefore escape every guard while still competing with
# docs/reference/current-state.md.
#
# DATA_PROVENANCE.md is the public data-boundary declaration. It is a CURRENT
# statement about what this repository ships (not a dated audit snapshot), it is
# in ACTIVE_EXTRA so every guard scans it, and `scripts/
# check_public_repository_boundary.py` enforces that README keeps linking it.
ROOT_ALLOWED_MARKDOWN = {path.name for path in ACTIVE_EXTRA if path.parent == Path(".")}


def _capability_is_implemented(root: Path, markers: tuple[str, ...]) -> bool:
    return all((root / marker).exists() for marker in markers)


def check_runtime_future_claims(docs: list[Path], errors: list[str], root: Path = ROOT) -> None:
    """Rule V: an implemented distributed-runtime capability must never be
    described as future/planned work in a CURRENT document.

    The truth source is the filesystem: if the Celery worker, the Redis
    per-thread lock, and the PostgreSQL checkpointer all exist in code, then a
    CURRENT doc that calls them future work is a factual contradiction, not a
    matter of wording.
    """
    for path in docs:
        rel = path.relative_to(root)
        for line_no, line in enumerate(text_lines(path), 1):
            if RUNTIME_NEGATION_RE.search(line):
                continue
            for capability, (markers, drift_re) in RUNTIME_CAPABILITIES.items():
                if not _capability_is_implemented(root, markers):
                    continue
                if drift_re.search(line):
                    errors.append(
                        f"runtime future-claim drift ({capability}) in {rel}:{line_no} — "
                        f"{', '.join(markers)} exist in code, so this capability is "
                        f"IMPLEMENTED and must not be described as future/planned work; "
                        f"reframe as an already-shipped capability or mark the line "
                        f"historical/negated"
                    )


# ---------------------------------------------------------------------------
# Guard Z: application-level semantic tracing must not be described as missing.
#
# Truth source: the span names actually passed to the telemetry helper at the
# production call sites. Nothing here encodes a verdict — if the call sites stop
# emitting spans, the guard goes quiet instead of demanding a doc rewrite.
# ---------------------------------------------------------------------------

#: Production call sites, i.e. the places that would emit a semantic span.
SEMANTIC_TRACING_CALL_SITES: tuple[str, ...] = (
    "runtime/executor.py",
    "rag/qdrant_knowledge_base.py",
    "llm/client.py",
    "tools/tool_registry.py",
)
_SPAN_CALL_RE = re.compile(r"span\(")
_SPAN_NAME_LITERAL_RE = re.compile(r'"(csai\.[A-Za-z0-9_.]+)"')
#: A span name is a literal in the *name* position of the call; attribute keys
#: come after ``attributes=`` and are not span names.
_SPAN_ARG_WINDOW = 240

#: The capability noun. Deliberately noun-based rather than sentence-based: the
#: guard must fire for any phrasing of "tracing is missing", not one fixed line.
TRACING_CAPABILITY_RE = re.compile(
    r"distributed\s+tracing|semantic\s+tracing|LLM\s+tracing|"
    r"应用语义|语义\s*span|语义\s*trace|"
    r"tracing|分布式追踪|链路追踪|追踪链路|"
    r"OpenTelemetry|\bOTel\b|OTEL_ENABLED|OPENTELEMETRY_ENABLED",
    re.IGNORECASE,
)

#: A "this capability is absent" marker on the same line as the tracing noun.
TRACING_MISSING_RE = re.compile(
    r"\bTODO\b|not\s+implemented|not\s+enabled|never\s+implemented|"
    r"未实现|尚未实现|没有实现|无实现|待实现|完全缺失",
    re.IGNORECASE,
)

#: Honest-status vocabulary. A line carrying any of these is stating a real
#: evidence state, so a bare ``not implemented`` elsewhere on it is not a
#: capability claim — e.g. "implemented / locally verified, live backend
#: NOT_VERIFIED", or a historical snapshot line.
#:
#: Deliberately case-sensitive for the ASCII status vocabulary. Case-insensitive
#: matching makes ``not implemented`` contain ``IMPLEMENTED``, which silently
#: exempts exactly the line this guard exists to catch. The repository writes
#: evidence states in uppercase (``NOT_VERIFIED``, ``IMPLEMENTED``); Chinese
#: tokens have no case to lose.
TRACING_STATUS_RE = re.compile(
    r"IMPLEMENTED|LOCALLY VERIFIED|CI VERIFIED|VERIFIED|NOT_MEASURED|"
    r"已实现|已落地|已具备|已启用|已接线|"
    r"历史|快照|当时|审计时|Historical|historical|Snapshot|snapshot|"
    r"不得|不能|勿|Never claim|never claim|尚无|无 artifact",
)


def wired_semantic_span_names(root: Path = ROOT) -> frozenset[str]:
    """Span names the production call sites actually emit, read from code.

    Deliberately derived: a marker file merely existing is not evidence that
    spans are wired, so the span literals in the call-site sources are what
    turns this guard on.
    """
    names: set[str] = set()
    for rel in SEMANTIC_TRACING_CALL_SITES:
        path = root / rel
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for match in _SPAN_CALL_RE.finditer(text):
            window = text[match.end() : match.end() + _SPAN_ARG_WINDOW]
            cut = window.find("attributes=")
            if cut != -1:
                window = window[:cut]
            names.update(_SPAN_NAME_LITERAL_RE.findall(window))
    return frozenset(names)


def check_semantic_tracing_drift(docs: list[Path], errors: list[str], root: Path = ROOT) -> None:
    """Guard Z: wired semantic spans must never be documented as not implemented.

    The three evidence levels are separate claims and only the first one is
    code-backed: semantic spans are IMPLEMENTED/LOCALLY VERIFIED, a live OTLP
    backend is NOT_VERIFIED, and production propagation is NOT_VERIFIED. This
    guard protects the first claim; it must never be used to promote the other
    two.
    """
    wired = wired_semantic_span_names(root)
    if not wired:
        return
    for path in docs:
        rel = path.relative_to(root)
        for line_no, line in enumerate(text_lines(path), 1):
            if not TRACING_CAPABILITY_RE.search(line):
                continue
            if not TRACING_MISSING_RE.search(line):
                continue
            if TRACING_STATUS_RE.search(line):
                continue
            errors.append(
                f"semantic-tracing drift in {rel}:{line_no} — spans "
                f"{', '.join(sorted(wired))} are wired in "
                f"{', '.join(SEMANTIC_TRACING_CALL_SITES)}, so application-level "
                f"semantic tracing is IMPLEMENTED / LOCALLY VERIFIED and must not be "
                f"described as TODO / not implemented. Separate the levels explicitly: "
                f"semantic tracing IMPLEMENTED, live OTLP collector NOT_VERIFIED, "
                f"production propagation NOT_VERIFIED"
            )


# ---------------------------------------------------------------------------
# Guard AA: CURRENT docs must point at the latest COMMITTED RAG preflight.
#
# Truth source: the preflight report.json files that Git actually tracks.
# Ordering comes from the artifact's own ``timestamp`` (falling back to the
# directory-name UTC stamp), never from filesystem mtime and never from a
# hardcoded id — otherwise the guard would itself drift on the next run.
# ---------------------------------------------------------------------------

RAG_EVIDENCE_GLOB = "artifacts/evaluation/rag-649/preflight-*/report.json"
_PREFLIGHT_RUN_ID_RE = re.compile(r"preflight-(\d{8}T\d{6}Z)")
#: A doc line that names a preflight artifact AND claims it is the current /
#: latest one. "current" is included because the drift this guard catches is
#: exactly "a newer artifact is committed but the doc still calls the old one
#: the current evidence".
PREFLIGHT_CLAIM_RE = re.compile(
    r"latest|newest|current(?:ly)?\s+(?:committed|archived|preflight|evidence)|"
    r"最新|当前(?:已)?提交|最新已提交|current\s+preflight|committed\s+preflight|"
    r"archived\s+preflight",
    re.IGNORECASE,
)
#: How many lines after a claim line still count as part of that claim. Markdown
#: wraps long artifact paths onto the next line, so a strictly per-line match
#: would miss the exact wording this guard exists to protect.
PREFLIGHT_CLAIM_LOOKAHEAD = 3
#: Markers that reframe the sentence as history rather than current truth.
PREFLIGHT_HISTORICAL_RE = re.compile(
    r"历史|上一版|早期|此前|先前|旧版|原样保留|不回填|保留为历史|作为历史|"
    r"historical|as\s+history|previously\s+committed|earlier\s+preflight|"
    r"previous\s+attempt|not\s+backfilled|preserved\s+as-is|was\s+then|"
    r"at\s+the\s+time|v1\s+schema\s+artifact",
    re.IGNORECASE,
)


def _sort_key(stamp: str) -> tuple[int, ...]:
    """Ordering key for a ``YYYYMMDDTHHMMSSZ`` stamp; unparsable sorts first."""
    try:
        return (
            int(stamp[0:4]),
            int(stamp[4:6]),
            int(stamp[6:8]),
            int(stamp[9:11]),
            int(stamp[11:13]),
            int(stamp[13:15]),
        )
    except (ValueError, IndexError):
        return (0,)


def latest_committed_preflight(root: Path = ROOT) -> tuple[str, str] | None:
    """``(run_id, report_path)`` of the newest Git-tracked preflight report.

    Only files Git tracks count: an untracked or ignored local run is not
    repository evidence, and promoting one would be a fabricated claim.
    Ordering uses the artifact's own ``timestamp``; the directory-name stamp is
    the documented fallback.
    """
    try:
        import subprocess

        tracked = subprocess.run(
            ["git", "ls-files", "-z", RAG_EVIDENCE_GLOB],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        tracked = ""
    candidates: list[tuple[tuple[int, ...], str, str]] = []
    for rel in (p for p in tracked.split("\0") if p):
        path = root / rel
        if not path.exists():
            continue
        run_id = path.parent.name
        stamp = ""
        try:
            data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
            raw = str(data.get("timestamp") or data.get("generated_at") or "")
            iso = re.match(r"(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})", raw)
            if iso:
                stamp = "".join(iso.groups())
            run_id = str(data.get("run_id") or run_id)
        except (ValueError, TypeError):
            pass
        if not stamp:
            found = _PREFLIGHT_RUN_ID_RE.search(run_id) or _PREFLIGHT_RUN_ID_RE.search(rel)
            stamp = found.group(1) if found else ""
        candidates.append((_sort_key(stamp), run_id, rel))
    if not candidates:
        return None
    _, run_id, rel = max(candidates)
    return run_id, rel


def check_rag_preflight_pointer_drift(
    docs: list[Path], errors: list[str], root: Path = ROOT
) -> None:
    """Guard AA: a CURRENT doc must not call a superseded preflight the latest.

    Scoped to CURRENT docs only (historical snapshots legitimately keep the
    artifact that was current when they were written) and scoped to
    preflight claims only — it says nothing about formal-metric status, which
    stays owned by ``scripts/rag_evidence_status.py``.
    """
    latest = latest_committed_preflight(root)
    if latest is None:
        return
    latest_run_id, latest_rel = latest
    latest_hit = _PREFLIGHT_RUN_ID_RE.search(latest_run_id)
    latest_stamp = latest_hit.group(1) if latest_hit else latest_run_id
    for path in docs:
        rel = path.relative_to(root)
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        for line_no, line in enumerate(lines, 1):
            if not PREFLIGHT_CLAIM_RE.search(line):
                continue
            # A markdown claim routinely wraps the path onto the next lines, so
            # the evidence window is the claim line plus a short look-ahead.
            window = "\n".join(lines[line_no - 1 : line_no + PREFLIGHT_CLAIM_LOOKAHEAD])
            cited = set(_PREFLIGHT_RUN_ID_RE.findall(window))
            cited.discard(latest_stamp)
            if not cited:
                continue
            if PREFLIGHT_HISTORICAL_RE.search(window):
                continue
            stale = sorted(cited)
            errors.append(
                f"rag preflight pointer drift in {rel}:{line_no} — claims "
                f"{', '.join(stale)} is the current/latest preflight, but the latest "
                f"Git-tracked preflight is {latest_run_id} ({latest_rel}). Either "
                f"repoint the claim at {latest_rel} or mark the older artifact as "
                f"historical; do not silently rewrite history"
            )


# ---------------------------------------------------------------------------
# Guard AB: no CURRENT engineering doc may upgrade a non-blocking RAG blocker
# into a global one.
#
# Truth source: the ``blockers[]`` entries of the latest committed preflight
# (same discovery as Guard AA). The verdict is read from the artifact — this
# guard never hardcodes which reranker blockers are blocking, so a future
# artifact that legitimately promotes one silences the rule instead of forcing
# a doc edit.
# ---------------------------------------------------------------------------

#: Blocker code whose reported scope the canonical RAG-evaluation doc is held to.
RERANKER_BLOCKER_CODE = "RERANKER_PROVIDER_AUTH"
#: Docs whose CURRENT claims about that code are guarded. The canonical
#: engineering source is the RAG evaluation reference (the narrative deep-dives
#: were removed from this public repository).
RERANKER_SEMANTICS_DOCS: frozenset[str] = frozenset({"docs/reference/rag-evaluation.md"})
#: How many lines either side of a hit still count as the same claim.
_SEMANTICS_WINDOW = 2
#: Wording that promotes the code to a global blocker, or asserts it is a
#: *blocking* blocker at all. Two distinct wrong claims, because the artifact
#: refutes both: (a) "this is what blocks the preflight", (b) "preflight treats
#: this as a blocker rather than a warning".
_BLOCKER_GLOBAL_CLAIM_RE = re.compile(
    r"primary\s+blocker|global\s+blocker|blocking\s*=\s*true|"
    r"blocks?\s+(?:the\s+)?(?:entire|whole|all)\s+"
    r"(?:preflight|experiment|experiments)|"
    r"列为\s*\**\s*blocker|当作\s*\**\s*blocker|视为\s*\**\s*blocker|"
    r"而不是\s*warning|而非\s*warning|"
    r"as\s+a\s+(?:\*\*)?blocker(?:\*\*)?\s+rather\s+than|"
    r"整个|全局|所有实验|全部实验|整体阻塞|全局阻塞|阻塞所有|主要原因",
    re.IGNORECASE,
)
#: Markers that make the surrounding sentence a negation or a historical note.
#: ``(?<!而)不是`` is load-bearing: plain ``不是`` is a substring of ``而不是``,
#: which is itself a wrong-claim marker, so without the lookbehind the guard
#: would negate its own finding.
_BLOCKER_CLAIM_NEGATION_RE = re.compile(
    r"(?<!而)不是|并非|而非|不能|不得|不等于|之前|原先|旧|历史|遗留|错误|不要|"
    r"\bnot\b|\bnever\b|\bno longer\b|rather than|previous|legacy|historical|must not",
    re.IGNORECASE,
)
#: Sentence terminators used to scope a finding to the sentence that names the
#: blocker code. Newlines are deliberately *not* boundaries: markdown soft-wraps
#: a sentence across lines, and the dense canonical RAG doc lists several
#: blocker codes on adjacent lines, so a fixed +/-N line window would attribute
#: another blocker's "primary blocker" wording to this code (a false positive
#: that would force a truthful doc edit).
_BLOCKER_SENTENCE_BOUNDARY = "。！？!?；;"


def _sentences_naming(text: str, needle: str) -> list[str]:
    """Return the sentence spans of ``text`` that contain ``needle``.

    Each span runs from the nearest preceding terminator to the nearest
    following terminator, so a wrong claim is attributed only to the sentence
    that actually names the blocker code.
    """
    spans: list[str] = []
    cursor = 0
    while True:
        idx = text.find(needle, cursor)
        if idx == -1:
            return spans
        left = idx
        while left > 0 and text[left - 1] not in _BLOCKER_SENTENCE_BOUNDARY:
            left -= 1
        right = idx + len(needle)
        while right < len(text) and text[right] not in _BLOCKER_SENTENCE_BOUNDARY:
            right += 1
        spans.append(text[left:right])
        cursor = idx + len(needle)


def latest_blocker_semantics(root: Path = ROOT) -> dict[str, dict] | None:
    """``{code: blocker_entry}`` from the latest committed preflight.

    Returns ``None`` when there is no committed preflight or the artifact has no
    structured ``blockers`` list, so the guard fails open instead of inventing
    semantics.
    """
    latest = latest_committed_preflight(root)
    if latest is None:
        return None
    path = root / latest[1]
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return None
    blockers = data.get("blockers")
    if not isinstance(blockers, list):
        return None
    out: dict[str, dict] = {}
    for entry in blockers:
        if isinstance(entry, dict) and isinstance(entry.get("code"), str):
            out[entry["code"]] = entry
    return out


def check_reranker_blocker_semantics(errors: list[str], root: Path = ROOT) -> None:
    """Guard AB: a non-blocking reranker blocker must not be written as global.

    Derived rule: read ``blocking`` from the latest committed preflight. If the
    artifact marks the code non-blocking, a guarded doc may not describe it as
    the primary/global blocker or as blocking every experiment. The runtime
    debt itself (silent fallback) stays legitimate and unguarded — only the
    evidence-scope claim is constrained.
    """
    semantics = latest_blocker_semantics(root)
    if not semantics:
        return
    entry = semantics.get(RERANKER_BLOCKER_CODE)
    if entry is None or entry.get("blocking") is not False:
        return  # artifact does not constrain this code, or it is blocking
    scope = entry.get("blocks_experiments")
    scope_text = ", ".join(scope) if isinstance(scope, list) and scope else "(none recorded)"
    for rel_str in sorted(RERANKER_SEMANTICS_DOCS):
        path = root / rel_str
        if not path.exists():
            continue
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        for line_no, line in enumerate(lines, 1):
            if RERANKER_BLOCKER_CODE not in line:
                continue
            lo = max(0, line_no - 1 - _SEMANTICS_WINDOW)
            hi = min(len(lines), line_no + _SEMANTICS_WINDOW)
            window = "\n".join(lines[lo:hi])
            claimed = False
            for sentence in _sentences_naming(window, RERANKER_BLOCKER_CODE):
                if not _BLOCKER_GLOBAL_CLAIM_RE.search(sentence):
                    continue
                if _BLOCKER_CLAIM_NEGATION_RE.search(sentence):
                    continue
                claimed = True
                break
            if not claimed:
                continue
            errors.append(
                f"reranker blocker semantics drift in {rel_str}:{line_no} — "
                f"{RERANKER_BLOCKER_CODE} is recorded as blocking=false with "
                f"blocks_experiments={scope_text} in the latest committed preflight, "
                f"so it must not be described as the primary/global blocker or as "
                f"blocking every experiment. Keep both facts: the runtime "
                f"silent-fallback defect is real, and this failure only invalidates "
                f"{scope_text} as a rerank evaluation"
            )


def check_docs_index_coverage(errors: list[str], root: Path = ROOT) -> None:
    """Rule W: the docs index must expose every current ADR/design/runbook for
    a shipped capability, otherwise a CURRENT doc is effectively unreachable."""
    index_path = root / "docs" / "README.md"
    if not index_path.exists():
        errors.append("docs index missing: docs/README.md")
        return
    index_text = index_path.read_text(encoding="utf-8", errors="replace")
    # Only consider relative link targets (docs/README.md links to ../README.md
    # and to reference/... etc.), so normalize both sides to repo-relative.
    linked: set[str] = set()
    for target in markdown_link_targets(index_text):
        if "://" in target:
            continue
        try:
            resolved = (index_path.parent / target).resolve().relative_to(root.resolve())
        except (ValueError, OSError):
            continue
        linked.add(str(resolved).replace("\\", "/"))
    for required, reason in REQUIRED_INDEX_ENTRIES:
        if required not in linked:
            errors.append(
                f"docs index missing entry for {required} ({reason}) — add it to "
                f"docs/README.md; CURRENT docs for shipped capabilities must be "
                f"reachable from the index"
            )


def check_api_reference_surface(errors: list[str], root: Path = ROOT) -> None:
    """Rule X: the API reference surface must equal the generated OpenAPI.

    The doc carries a machine-readable anchor; its numbers are compared against
    `app.openapi()`. Human-maintained counts are exactly how "53 HTTP paths"
    survived long after the surface grew to 58.
    """
    doc_path = root / API_REFERENCE_DOC
    if not doc_path.exists():
        errors.append(f"API reference missing: {API_REFERENCE_DOC}")
        return
    text = doc_path.read_text(encoding="utf-8", errors="replace")
    match = API_SURFACE_ANCHOR_RE.search(text)
    if match is None:
        errors.append(
            f"{API_REFERENCE_DOC} has no machine-checkable surface anchor — add a line of the "
            f"form '<!-- openapi-surface: paths=N operations=N api_operations=N -->'; "
            f"API counts must come from the generator, not from a human"
        )
        return
    doc_paths, doc_ops, doc_api_ops = (int(g) for g in match.groups())

    try:
        from api.app_factory import app as _fastapi_app
    except ImportError as exc:  # pragma: no cover - environment problem, not drift
        warnings_append(
            f"could not import api.app_factory ({exc}); skipped API-reference surface verification"
        )
        return
    except Exception as exc:  # noqa: BLE001 - app import must not mask drift
        errors.append(
            f"api.app_factory raised {type(exc).__name__} while building app.openapi(); "
            f"cannot verify {API_REFERENCE_DOC} surface — fix the import rather than "
            f"silently skipping the guard"
        )
        return

    try:
        spec = _fastapi_app.openapi()
    except Exception as exc:  # noqa: BLE001
        errors.append(
            f"app.openapi() raised {type(exc).__name__}; cannot verify {API_REFERENCE_DOC} surface"
        )
        return

    real_paths = spec.get("paths", {})
    http_methods = {"get", "post", "put", "patch", "delete", "head", "options"}
    real_ops = sum(
        1 for methods in real_paths.values() for method in methods if method.lower() in http_methods
    )
    real_api_ops = sum(
        1
        for path, methods in real_paths.items()
        for method in methods
        if method.lower() in http_methods and path.startswith("/api/")
    )
    for label, doc_value, real_value in (
        ("paths", doc_paths, len(real_paths)),
        ("operations", doc_ops, real_ops),
        ("api_operations", doc_api_ops, real_api_ops),
    ):
        if doc_value != real_value:
            errors.append(
                f"API reference surface drift ({label}) — {API_REFERENCE_DOC} says "
                f"{doc_value} but app.openapi() yields {real_value}; regenerate with "
                f"`python3 scripts/generate_openapi.py` and update the anchor"
            )


def _split_sections(lines: list[str]) -> list[tuple[int, str, str]]:
    """Split a document into heading-delimited sections.

    Returns (first_line_no, heading, body) tuples. Content before the first
    heading becomes a section with an empty heading, so front-matter is checked
    too.
    """
    sections: list[tuple[int, str, str]] = []
    heading = ""
    start_line = 1
    body: list[str] = []
    for idx, line in enumerate(lines, 1):
        if _HEADING_RE.match(line):
            sections.append((start_line, heading, "\n".join(body)))
            heading = line
            start_line = idx
            body = []
        else:
            body.append(line)
    sections.append((start_line, heading, "\n".join(body)))
    return sections


def check_multi_worker_deployment_truth(
    docs: list[Path], errors: list[str], root: Path = ROOT
) -> None:
    """Rule Y: a CURRENT deployment-facing doc that describes multi-worker /
    multi-replica deployment must state all three cross-process invariants
    (PostgreSQL checkpoint, Redis session, Redis per-thread lock). Naming only
    some of them is how "we only need Redis for multi-worker" style drift enters
    the docs.

    Scope is the explicit `MULTI_WORKER_DEPLOY_DOCS` allowlist, and the check is
    document-scoped (one statement of the stack is enough for a deployment doc).
    """
    for path in docs:
        rel = path.relative_to(root).as_posix()
        if rel not in MULTI_WORKER_DEPLOY_DOCS:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if not MULTI_WORKER_DEPLOY_RE.search(text):
            continue
        missing = [
            label for label, pattern in MULTI_WORKER_REQUIRED_TERMS if not pattern.search(text)
        ]
        if missing:
            errors.append(
                f"multi-worker deployment doc {rel} omits cross-process invariant(s): "
                f"{', '.join(missing)} — any CURRENT deployment doc describing "
                f"multi-worker / multi-replica deployment must state PostgreSQL "
                f"checkpoint + Redis session + Redis per-thread lock together"
            )


def check_no_root_level_audit_snapshots(errors: list[str], root: Path = ROOT) -> None:
    """Rule Z: no point-in-time audit snapshot may live at the repository root.

    Root markdown outside `ACTIVE_EXTRA` is invisible to `discover_docs`, so it
    would escape every guard while still competing with
    docs/reference/current-state.md for the title of Current Truth.
    """
    offenders = sorted(p.name for p in root.glob("*.md") if p.name not in ROOT_ALLOWED_MARKDOWN)
    for name in offenders:
        errors.append(
            f"root-level markdown {name} escapes the doc guards (only "
            f"{sorted(ROOT_ALLOWED_MARKDOWN)} are scanned at the root) and can "
            f"compete with docs/reference/current-state.md — move it to "
            f"docs/reports/audit/ with a self-declaring banner line "
            f"('> **HISTORICAL AUDIT SNAPSHOT**' as a blockquote in the preamble), "
            f"or list it in ACTIVE_EXTRA"
        )


def collect_known_env_keys(root: Path = ROOT) -> frozenset[str]:
    """Machine-derived env surface: core/config.py constants + env reads in
    any Python module + .env.example/.env.test keys + compose/deploy/workflow
    env references. Over-collection is safe (guard fails toward allowing)."""

    keys: set[str] = set()

    config_path = root / "core" / "config.py"
    if config_path.exists():
        text = config_path.read_text(encoding="utf-8", errors="replace")
        keys |= set(re.findall(r"^([A-Z][A-Z0-9_]{2,})\s*=", text, re.MULTILINE))

    py_read_re = re.compile(
        r"(?:os\.getenv|(?<![A-Za-z_])getenv|_int_env|_float_env|_str_env|"
        r"os\.environ\.get)\(\s*[\"']([A-Z][A-Z0-9_]+)[\"']"
        r"|os\.environ\[\s*[\"']([A-Z][A-Z0-9_]+)[\"']\s*\]"
    )
    for path in root.rglob("*.py"):
        if SKIP_PARTS.intersection(path.parts):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for match in py_read_re.finditer(text):
            keys.add(match.group(1) or match.group(2))

    for name in (".env.example", ".env.test"):
        p = root / name
        if p.exists():
            keys |= set(
                re.findall(
                    r"^([A-Z][A-Z0-9_]+)=",
                    p.read_text(encoding="utf-8", errors="replace"),
                    re.MULTILINE,
                )
            )

    yml_paths: list[Path] = list(root.glob("docker-compose*.yml"))
    deploy_dir = root / "deploy"
    if deploy_dir.is_dir():
        yml_paths.extend(deploy_dir.rglob("*.yml"))
        yml_paths.extend(deploy_dir.rglob("*.yaml"))
    workflows_dir = root / ".github" / "workflows"
    if workflows_dir.is_dir():
        yml_paths.extend(workflows_dir.glob("*.yml"))
        yml_paths.extend(workflows_dir.glob("*.yaml"))
    for path in yml_paths:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        keys |= set(re.findall(r"\$\{([A-Z][A-Z0-9_]+)", text))
        keys |= set(
            re.findall(
                r"^\s*(?:-\s*)?([A-Z][A-Z0-9_]{2,})\s*[:=]\s*[\"']?\S",
                text,
                re.MULTILINE,
            )
        )

    return frozenset(keys)


def check_env_references(docs: list[Path], errors: list[str], root: Path = ROOT) -> None:
    """Guard S: env-shaped tokens in active docs must resolve to a real config
    surface, or the line must mark them historical/negative (不存在/已移除/…).
    This is the doc-side counterpart of check_env_coverage."""

    known = collect_known_env_keys(root)
    for path in docs:
        rel = path.relative_to(root)
        for line_no, line in enumerate(text_lines(path), 1):
            if HISTORICAL_CONTEXT.search(line):
                continue
            if not ENV_USAGE_CONTEXT_RE.search(line):
                continue
            reported: set[str] = set()
            for match in ENV_TOKEN_RE.finditer(line):
                token = match.group(0)
                if token in known or token in ENV_NON_VAR_ALLOWLIST or token in reported:
                    continue
                tail = line[match.end() :]
                # Flag when the token is assigned (KEY=value / KEY: value) or
                # the line explicitly frames it as env usage (环境变量/.env/
                # export/getenv). Bare prose mentions of code constants stay
                # out of scope.
                assigned = bool(re.match(r"\s*[:=]", tail)) or bool(
                    ENV_ASSIGN_SHAPE_RE.search(line.strip()) and line.strip().startswith(token)
                )
                if not assigned and not ENV_USAGE_CONTEXT_RE.search(line):
                    continue
                if ENV_NEGATIVE_BEFORE_RE.search(line[: match.start()]):
                    continue
                reported.add(token)
                errors.append(
                    f"unresolved env reference: {rel}:{line_no} mentions "
                    f"`{token}` — not found in core/config.py, code env reads, "
                    f".env.example/.env.test, or compose/workflow env; fix the "
                    f"name or mark the line historical/negative"
                )


# ---- Guard AJ: Agent Eval V1 truth + active-file formatting.
#
# Two stale contradictions were found: docs/limitations.md described the Agent
# behaviour eval harness as "未开始" and docs/production-readiness.md described
# Agent behaviour regression eval as "未实现", even though Agent Eval V1 ships
# (real compiled graph + scripted LLM + JSONL case set). This guard derives
# "implemented" from the filesystem and forbids the stale claim. It also guards
# the markdown list-merge bug and missing trailing newlines in named active
# config/runbook files.
AGENT_EVAL_STALE_CLAIM_RE = re.compile(
    r"Agent\s*行为(?:评测|回归评测)\s*(?:harness)?[^\n]{0,40}?"
    r"(?:未开始|未实现|尚未实现|待实现|计划中)",
)
# A sentence-ending punctuation followed by 2+ spaces and a list dash on the
# SAME line is a merged list item (the bug that hit current-state.md).
MARKDOWN_MERGED_BULLET_RE = re.compile(r"[。.!?]\s{2,}-\s+\S")
ACTIVE_EOL_REQUIRED = (
    "monitoring/prometheus.yml",
    "monitoring/alert_rules.yml",
    "monitoring/alert_rules_test.yml",
    "docs/operations/distributed-runtime-runbook.md",
    "deploy/compose/docker-compose.yml",
    "deploy/compose/docker-compose.monitoring.yml",
)


def check_agent_eval_truth_and_formatting(
    docs: list[Path], errors: list[str], root: Path = ROOT
) -> None:
    agent_eval_implemented = (root / "evaluation" / "agent_eval" / "harness.py").exists() and (
        root / "tests" / "eval" / "agent_cases.jsonl"
    ).exists()

    for path in docs:
        rel = path.relative_to(root)
        for line_no, line in enumerate(text_lines(path), 1):
            if agent_eval_implemented and AGENT_EVAL_STALE_CLAIM_RE.search(line):
                errors.append(
                    f"stale Agent Eval claim: {rel}:{line_no} describes the Agent "
                    f"behaviour eval as future/not-implemented, but Agent Eval V1 "
                    f"(real-graph scripted replay + JSONL cases) is implemented — "
                    f"cite docs/reference/agent-evaluation.md"
                )
            if MARKDOWN_MERGED_BULLET_RE.search(line):
                errors.append(
                    f"markdown list-merge: {rel}:{line_no} has a list item merged onto "
                    f"the previous sentence (punctuation + spaces + `-`); split into "
                    f"separate lines"
                )

    for rel in ACTIVE_EOL_REQUIRED:
        path = root / rel
        if not path.exists():
            continue
        data = path.read_bytes()
        if data and not data.endswith(b"\n"):
            errors.append(
                f"missing trailing newline: {rel} — active config/runbook files must "
                f"end with a newline"
            )


def check_business_requirements_alignment(errors: list[str], root: Path = ROOT) -> None:
    """Keep business acceptance docs aligned with the Agent Eval contract.

    Metric names are read from the canonical Python tuple rather than copied
    into this guard, so additions to the contract require documentation updates.
    """
    contract_path = root / "evaluation" / "agent_eval" / "contract.py"
    contract_metrics: set[str] = set()
    if contract_path.exists():
        try:
            tree = ast.parse(contract_path.read_text(encoding="utf-8"))
            for node in tree.body:
                if not isinstance(node, ast.Assign | ast.AnnAssign):
                    continue
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if not any(
                    isinstance(target, ast.Name) and target.id == "METRIC_NAMES"
                    for target in targets
                ):
                    continue
                value = node.value
                if isinstance(value, ast.Tuple | ast.List):
                    contract_metrics = {
                        item.value
                        for item in value.elts
                        if isinstance(item, ast.Constant) and isinstance(item.value, str)
                    }
                break
        except (OSError, SyntaxError) as exc:
            errors.append(f"cannot read Agent Eval metric contract: {contract_path}: {exc}")
    else:
        errors.append(f"missing Agent Eval metric contract: {contract_path.relative_to(root)}")

    agent_eval_doc = root / "docs" / "reference" / "agent-evaluation.md"
    business_doc = root / "docs" / "requirements" / "business-requirements.md"
    for path in (agent_eval_doc, business_doc):
        if not path.exists():
            errors.append(
                f"missing current requirements/evaluation document: {path.relative_to(root)}"
            )

    if agent_eval_doc.exists() and contract_metrics:
        text = agent_eval_doc.read_text(encoding="utf-8")
        missing = sorted(metric for metric in contract_metrics if f"`{metric}`" not in text)
        if missing:
            errors.append(
                "Agent Eval documentation omits canonical metrics from contract.py: "
                + ", ".join(missing)
            )

    if business_doc.exists():
        text = business_doc.read_text(encoding="utf-8")
        if "NOT_MEASURED" not in text or "人工基线" not in text:
            errors.append(
                "business requirements must explicitly mark the human baseline NOT_MEASURED"
            )
        required_acceptance_metrics = {
            "tool_execution_success_rate",
            "recovery_rate",
            "human_intervention_rate",
            "safety_violation_rate",
        }
        missing = sorted(
            metric for metric in required_acceptance_metrics if f"`{metric}`" not in text
        )
        if missing:
            errors.append(
                "business requirements omit required Agent Eval acceptance metrics: "
                + ", ".join(missing)
            )


def main() -> int:
    errors: list[str] = []
    warnings: list[str] = []
    globals()["_WARNINGS"] = warnings
    docs = discover_docs()
    for path in docs:
        text = path.read_text(encoding="utf-8", errors="replace")
        check_links(path, text, errors)
        check_file_refs_line_aware(path, text, errors)

    check_mermaid_diagram_structure(docs, errors)
    check_env_coverage(errors)
    check_canonical_config(errors)
    check_openapi_snapshot(errors)
    check_benchmark_metadata(errors)
    check_stale_terms(docs, warnings, errors)
    check_test_count_framing(docs, errors)
    check_rag_eval_references(docs, errors)
    check_unproven_current_metrics(docs, errors)
    check_rag_status_agreement(docs, errors)
    check_makefile_doc_targets(errors, docs=docs)
    check_tracked_ignored_files(errors, warnings)
    # Final-closeout guards (2026-09-30): reverse existence claims, stale
    # embedding semantics, latency absolutes, production framing.
    check_negative_existence_claims(docs, errors)
    check_stale_embedding_fallback(docs, errors)
    check_latency_absolutes(docs, errors)
    check_production_claims(docs, errors)
    check_env_references(docs, errors)
    check_lifecycle_vocabulary(docs, errors)
    check_no_v64_claim(docs, errors)
    # Distributed Agent Runtime semantic-drift guards (v4).
    check_runtime_future_claims(docs, errors)
    # Application-level semantic tracing drift guard.
    check_semantic_tracing_drift(docs, errors)
    # RAG preflight evidence-pointer drift guard.
    check_rag_preflight_pointer_drift(docs, errors)
    # RAG blocker-scope semantics guard (reads the latest committed preflight).
    check_reranker_blocker_semantics(errors)
    check_docs_index_coverage(errors)
    check_api_reference_surface(errors)
    check_multi_worker_deployment_truth(docs, errors)
    check_no_root_level_audit_snapshots(errors)
    # HITL + canonical AgentRun state-machine drift guards.
    check_openapi_counts_are_generated(docs, errors)
    check_run_state_machine_completeness(docs, errors)
    check_hitl_enabled_default(docs, errors)
    check_hitl_fastpath_not_claimed(docs, errors)
    check_real_erp_write_not_verified(docs, errors)
    # Side-effect ledger: operation_key recommendation + atomic terminal-state commit.
    check_side_effect_operation_key_recommendation(docs, errors)
    # Reconciler alerting must match monitoring/alert_rules.yml, not stale prose.
    check_reconciler_alert_wiring_drift(docs, errors)
    # Tool side effects are deduplicated by the local ledger, never delivered
    # exactly-once end-to-end.
    check_exactly_once_claim_scope(docs, errors)
    check_approval_surface_present(errors)
    # MCP main-state and RAG current-blocker drift guards (issue #103).
    check_mcp_main_state_drift(docs, errors)
    check_rag_current_blocker_drift(docs, errors)
    check_rag_unresolved_blocker_drift(docs, errors)
    check_agent_eval_truth_and_formatting(docs, errors)
    check_business_requirements_alignment(errors)

    if globals()["_WARNINGS"]:
        for warning in globals()["_WARNINGS"]:
            print(f"WARN: {warning}")
    if errors:
        for error in errors:
            print(f"ERROR: {error}")
        print(f"FAIL: {len(errors)} error(s), checked {len(docs)} active documents")
        return 1
    print(
        f"OK: checked {len(docs)} active documents — links, file references, env coverage, "
        f"canonical model config, OpenAPI snapshot, benchmark metadata, stale terminology, "
        f"test-count framing, RAG eval references, unproven metric claims, "
        f"RAG status agreement, "
        f"make targets (all active docs), tracked-ignored hygiene, "
        f"negative-existence claims, stale embedding-fallback semantics, "
        f"latency absolutes, production framing, env references, "
        f"runtime future-claims, semantic-tracing drift, rag preflight pointer drift, "
        "rag reranker blocker semantics, "
        "docs-index coverage, "
        "API-reference surface, "
        f"multi-worker deployment truth, root-level snapshot hygiene, "
        f"mermaid diagram structure, "
        f"generated-only OpenAPI counts, AgentRun state-machine completeness, "
        f"HITL_ENABLED default, HITL fast-path coverage, real-ERP-write evidence, "
        f"side-effect operation_key recommendation + commit fencing, "
        f"reconciler alert wiring, "
        f"exactly-once claim scope, "
        f"approval API surface, MCP main-state drift, RAG current-blocker drift, "
        f"RAG unresolved-blocker drift, Agent Eval V1 truth + active-file formatting, "
        f"business requirements / Agent Eval metric alignment"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
