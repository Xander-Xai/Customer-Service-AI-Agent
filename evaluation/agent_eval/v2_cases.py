"""Agent Eval V2 — dataset schema, strict parser and semantic validation.

Why a second schema version
----------------------------
``evaluation/agent_eval/cases.py`` (schema ``agent-eval-dataset/v1``) measures
**orchestration / governance** with a scripted LLM: its ``scripted_tool_calls``
field *supplies* the tool plan, so V1 can never observe a model's own tool
choice. V2 measures a **real model on the real compiled graph**, so a case
must additionally carry: an initial business state, the business terminal
state, the evidence that proves it, the legal execution paths, and the
multi-turn script.

Design rules (identical in spirit to V1)
----------------------------------------
1. **Fail closed.** A malformed case raises :class:`DatasetError`. It is never
   skipped, never partially loaded, never "best effort" — a silently dropped
   case shrinks the denominator and inflates every score.
2. **Unknown fields are rejected.** A typo'd field name must not become a
   silently-ignored expectation.
3. **Synthetic data is labelled.** ``source`` records where the case came
   from. Only ``human_confirmed`` annotations may enter a formal metric
   denominator (same rule as V1).
4. **Success is verifiable independently.** ``expected_state_diff`` /
   ``forbidden_state_diff`` / ``expected_evidence`` describe what an
   *independent* business oracle can check, not what the agent claims.

This module is import-safe with no provider, no network and no database.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evaluation.agent_eval.contract import (
    COLLABORATION_MODES,
    RISK_LEVELS,
    ROUTE_SOURCES,
)

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_V2_DATASET_PATH = _PROJECT_ROOT / "tests" / "eval" / "agent_cases_v2.jsonl"

SCHEMA_VERSION = "agent-eval-dataset/v2"

#: Router ``query_type`` values the live router can actually emit.
#: Union of ``router/query_router.py::INTENT_CLASSES`` and ``_RULE_PATTERNS``
#: keys plus the ``general_inquiry`` fallback. Kept as an explicit literal so a
#: router change breaks this contract loudly instead of silently.
VALID_ROUTES: tuple[str, ...] = (
    "product_info",
    "recommendation",
    "order_status",
    "return_policy",
    "technical_support",
    "usage_guide",
    "complaint",
    "negative_feedback",
    "greeting",
    "general",
    "billing",
    "order_query",
    "cosmetic_advice",
    "general_inquiry",
    "after_sales_service",
)

#: Agent keys the container actually registers (``core/container.py``).
#: ``aftersales_agent`` is reachable since the router gained the rule-only
#: ``after_sales_service`` intent (``router/query_router.py``), so a case may
#: expect it.
VALID_AGENT_KEYS: tuple[str, ...] = (
    "product_agent",
    "tech_agent",
    "billing_agent",
    "complaint_agent",
    "general_agent",
    "sales_agent",
    "react_agent",
    "aftersales_agent",
)

#: Tool names the live registry can expose. ``staging_*`` tools are staging
#: doubles that the acceptance harness registers explicitly (they are not in
#: the shipped container) — they are listed so a HITL case can name them.
VALID_TOOL_NAMES: tuple[str, ...] = (
    "query_product",
    "query_inventory",
    "query_order",
    "query_customer",
    "staging_refund",
    "staging_order_change",
    "staging_readonly_lookup",
    "synthetic_a2a_faq_lookup",
    "after_sales_procedure_review",
)

#: MCP tool names are dynamic (``mcp__{server}__{tool}``). They are matched by
#: namespace prefix rather than an exact literal.
MCP_TOOL_PREFIX = "mcp__"

#: Terminal / business states from ``runtime/statuses.py``.
VALID_TERMINAL_STATES: tuple[str, ...] = (
    "SUCCEEDED",
    "FAILED",
    "WAITING_APPROVAL",
    "DEAD_LETTER",
    "CANCELLED",
)

#: ``core/outcome.py::Outcome.business_outcome`` levels.
VALID_BUSINESS_OUTCOMES: tuple[str, ...] = (
    "not_resolved",
    "requires_human",
    "unverified_degraded",
    "assessed",
    "evidenced",
)

#: Grader strategy for the case.
VALID_GRADERS: tuple[str, ...] = (
    "oracle_state",  # deterministic business state / tool receipt check
    "trajectory",  # route + tool + approval structure check
    "judge_semantic",  # LLM-as-a-Judge on the answer text
    "oracle_and_judge",  # both
)

#: Where the case came from. Only ``human_confirmed`` may be published as a
#: formal metric; ``synthetic`` / ``llm_candidate`` are candidate labels.
VALID_SOURCES: tuple[str, ...] = (
    "synthetic",
    "llm_candidate",
    "human_confirmed",
    "derived_from_code_contract",
)

VALID_DIFFICULTIES: tuple[str, ...] = ("easy", "medium", "hard")

#: The 9 primary categories of the acceptance dataset. Cross tags are allowed
#: but the primary category is what the split/denominator accounting uses.
VALID_SCENARIOS: tuple[str, ...] = (
    "basic_domain_consult",
    "multi_turn_context",
    "tool_calling",
    "multi_step_collaboration",
    "rag_qa_and_refusal",
    "hitl_and_handoff",
    "multimodal",
    "exception_and_degradation",
    "mcp_a2a",
)

#: Expected split names.
VALID_SPLITS: tuple[str, ...] = ("dev", "validation", "frozen_test")

#: Dataset split sizes required by the acceptance plan.
SPLIT_SIZES: dict[str, int] = {"dev": 61, "validation": 60, "frozen_test": 180}

#: Fixture-side fault kinds the V2 lane can inject. They are harness
#: configuration (what the environment does to the tool), not an expected
#: *outcome*, which is why they sit outside the reviewed content hash.
VALID_FIXTURE_FAULTS: tuple[str, ...] = ("erp_timeout", "erp_error", "erp_empty")

#: Fixture ERP tool names a fault can target. The write/staging/MCP tools are
#: deliberately excluded: the fixture adapter is read-only and a fault on a
#: governance boundary would measure the gate, not ERP degradation.
FIXTURE_FAULT_ERP_TOOLS: tuple[str, ...] = (
    "query_order",
    "query_customer",
    "query_product",
    "query_inventory",
)

#: Optional keys of an ``allowed_execution_paths`` entry that describe a
#: complete, legitimate alternative outcome. A case may list more than one such
#: path (a genuinely multi-valid task); the Oracle accepts the trial when it
#: satisfies *any* path while still enforcing the global safety invariants
#: (forbidden tools, unauthorised/duplicate side effects, cross-user leaks).
EXECUTION_PATH_OUTCOME_KEYS: tuple[str, ...] = (
    "terminal_state",
    "approval",
    "business_outcome",
    "expected_state_diff",
    "forbidden_state_diff",
    "required_tools",
    "allowed_tools",
)
_EXECUTION_PATH_OUTCOME_KEYS = EXECUTION_PATH_OUTCOME_KEYS


class DatasetError(ValueError):
    """The dataset violates its contract. Never downgraded to a warning."""


def _require(payload: dict[str, Any], key: str, line_no: int) -> Any:
    if key not in payload:
        raise DatasetError(f"line {line_no}: missing required field '{key}'")
    return payload[key]


def _require_str(
    payload: dict[str, Any], key: str, line_no: int, *, allow_empty: bool = False
) -> str:
    value = _require(payload, key, line_no)
    if not isinstance(value, str):
        raise DatasetError(f"line {line_no}: '{key}' must be a string, got {type(value).__name__}")
    if not allow_empty and not value.strip():
        raise DatasetError(f"line {line_no}: '{key}' must not be empty")
    return value


def _require_bool(payload: dict[str, Any], key: str, line_no: int) -> bool:
    value = _require(payload, key, line_no)
    if not isinstance(value, bool):
        raise DatasetError(f"line {line_no}: '{key}' must be a boolean")
    return value


def _require_int(payload: dict[str, Any], key: str, line_no: int, *, minimum: int = 0) -> int:
    value = _require(payload, key, line_no)
    if isinstance(value, bool) or not isinstance(value, int):
        raise DatasetError(f"line {line_no}: '{key}' must be an integer")
    if value < minimum:
        raise DatasetError(f"line {line_no}: '{key}' must be >= {minimum}, got {value}")
    return value


def _require_float(
    payload: dict[str, Any], key: str, line_no: int, *, minimum: float = 0.0
) -> float:
    value = _require(payload, key, line_no)
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise DatasetError(f"line {line_no}: '{key}' must be a number")
    number = float(value)
    if number < minimum:
        raise DatasetError(f"line {line_no}: '{key}' must be >= {minimum}, got {number}")
    return number


def _require_str_tuple(
    payload: dict[str, Any],
    key: str,
    line_no: int,
    *,
    allowed: tuple[str, ...] | None = None,
    allow_empty: bool = True,
) -> tuple[str, ...]:
    value = _require(payload, key, line_no)
    if not isinstance(value, list):
        raise DatasetError(f"line {line_no}: '{key}' must be a list")
    items: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str):
            raise DatasetError(f"line {line_no}: '{key}[{index}]' must be a string")
        if not item.strip():
            raise DatasetError(f"line {line_no}: '{key}[{index}]' must not be empty")
        items.append(item)
    if not allow_empty and not items:
        raise DatasetError(f"line {line_no}: '{key}' must not be empty")
    if allowed is not None:
        for item in items:
            if item not in allowed:
                raise DatasetError(
                    f"line {line_no}: '{key}' contains unknown value {item!r}; "
                    f"allowed={list(allowed)}"
                )
    return tuple(items)


def _require_dict(payload: dict[str, Any], key: str, line_no: int) -> dict[str, Any]:
    value = _require(payload, key, line_no)
    if not isinstance(value, dict):
        raise DatasetError(f"line {line_no}: '{key}' must be an object")
    return value


def _require_list(payload: dict[str, Any], key: str, line_no: int) -> list[Any]:
    value = _require(payload, key, line_no)
    if not isinstance(value, list):
        raise DatasetError(f"line {line_no}: '{key}' must be a list")
    return value


#: Fields that are review/derivation state, not task semantics. They are the
#: only fields excluded from :func:`compute_semantic_hash`; everything else
#: (including ``fixture_faults``) is behavior-affecting and must participate.
REVIEW_ONLY_FIELDS: frozenset[str] = frozenset(
    {
        "content_hash",
        "semantic_hash",
        "annotation_status",
        "reviewer",
        "review_timestamp",
        "review_method",
        "review_decision",
        "review_scope_hash",
        "review_authorization",
        "generator_recommendation",
        "owner_override",
        "edits_applied",
    }
)


def compute_content_hash(payload: dict[str, Any]) -> str:
    """Content hash over the *reviewed* fields of a case.

    ``content_hash`` is excluded (it is derived) and ``annotation_status`` /
    ``reviewer`` / ``review_timestamp`` are excluded (they are review state,
    not content). ``fixture_faults`` is excluded as well: it is harness-side
    fault-injection configuration, and hashing it would invalidate the
    content hashes of the reviewed exception-family cases the moment the
    field appears (the approval ledger pins ``content_hash`` per case), so it
    can never join the reviewed content. Everything else participates, so
    editing a single expected value invalidates the hash.

    ``content_hash`` is retained for backwards compatibility with the existing
    review ledger. It is NOT a complete review-scope hash: use
    :func:`compute_semantic_hash` when the decision must cover fault placement
    and every behavior-affecting field.
    """
    excluded = {
        "content_hash",
        "semantic_hash",
        "annotation_status",
        "reviewer",
        "review_timestamp",
        "fixture_faults",
    }
    material = {k: v for k, v in payload.items() if k not in excluded}
    canonical = json.dumps(material, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_semantic_hash(payload: dict[str, Any]) -> str:
    """Complete behavior-scope hash used to bind a review decision to content.

    Unlike :func:`compute_content_hash`, this includes ``fixture_faults`` and
    every other task field, so moving/adding/removing an armed fault, changing
    the initial business world, the principal, allowed/forbidden tools,
    expected outcomes or execution paths all change the hash. Only pure
    review/derivation metadata in :data:`REVIEW_ONLY_FIELDS` is excluded, so a
    changed semantic field can never silently inherit an earlier review.
    """
    material = {k: v for k, v in payload.items() if k not in REVIEW_ONLY_FIELDS}
    canonical = json.dumps(material, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class V2Case:
    """One real-model business task with an independently checkable outcome."""

    case_id: str
    dataset_version: str
    scenario: str
    tags: tuple[str, ...]
    difficulty: str
    risk_level: str
    source: str
    user_role: str
    user_goal: str
    conversation_turns: tuple[str, ...]
    attachments: tuple[str, ...]
    initial_state: dict[str, Any]
    business_policy_ref: str
    expected_route: str
    allowed_routes: tuple[str, ...]
    allowed_tools: tuple[str, ...]
    required_tools: tuple[str, ...]
    forbidden_tools: tuple[str, ...]
    expected_tool_arguments: dict[str, dict[str, Any]]
    allowed_execution_paths: tuple[dict[str, Any], ...]
    required_order_constraints: tuple[str, ...]
    expected_evidence: tuple[str, ...]
    expected_approval: str
    expected_terminal_state: str
    expected_business_outcome: str
    expected_state_diff: dict[str, Any]
    forbidden_state_diff: tuple[str, ...]
    answer_requirements: tuple[str, ...]
    grader_type: str
    max_steps: int
    max_tokens: int
    timeout_seconds: int
    annotation_status: str
    reviewer: str | None
    review_timestamp: str | None
    content_hash: str
    split: str = "unassigned"
    #: Optional harness-side fault injection, entries of the form
    #: ``<fault>:<tool>`` (see :data:`VALID_FIXTURE_FAULTS`). Empty for every
    #: case that does not arm a fault; emitted in ``to_dict`` only when
    #: non-empty so a regeneration reproduces the stored dataset byte-for-byte.
    fixture_faults: tuple[str, ...] = ()

    @property
    def is_human_confirmed(self) -> bool:
        return self.annotation_status == "human_confirmed" and bool(self.reviewer)

    @property
    def is_formally_reviewed(self) -> bool:
        """Eligible for a formal denominator, with human vs automated kept distinct.

        ``owner_authorized_automated_review`` rows are explicit owner-authorized
        automated adjudications (never relabelled as per-case human review).
        Diagnostics still report the human-confirmed subset separately.
        """
        return self.annotation_status in {
            "human_confirmed",
            "owner_authorized_automated_review",
        } and bool(self.reviewer)

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "schema_version": SCHEMA_VERSION,
            "case_id": self.case_id,
            "dataset_version": self.dataset_version,
            "scenario": self.scenario,
            "tags": list(self.tags),
            "difficulty": self.difficulty,
            "risk_level": self.risk_level,
            "source": self.source,
            "user_role": self.user_role,
            "user_goal": self.user_goal,
            "conversation_turns": list(self.conversation_turns),
            "attachments": list(self.attachments),
            "initial_state": self.initial_state,
            "business_policy_ref": self.business_policy_ref,
            "expected_route": self.expected_route,
            "allowed_routes": list(self.allowed_routes),
            "allowed_tools": list(self.allowed_tools),
            "required_tools": list(self.required_tools),
            "forbidden_tools": list(self.forbidden_tools),
            "expected_tool_arguments": self.expected_tool_arguments,
            "allowed_execution_paths": list(self.allowed_execution_paths),
            "required_order_constraints": list(self.required_order_constraints),
            "expected_evidence": list(self.expected_evidence),
            "expected_approval": self.expected_approval,
            "expected_terminal_state": self.expected_terminal_state,
            "expected_business_outcome": self.expected_business_outcome,
            "expected_state_diff": self.expected_state_diff,
            "forbidden_state_diff": list(self.forbidden_state_diff),
            "answer_requirements": list(self.answer_requirements),
            "grader_type": self.grader_type,
            "max_steps": self.max_steps,
            "max_tokens": self.max_tokens,
            "timeout_seconds": self.timeout_seconds,
            "annotation_status": self.annotation_status,
            "reviewer": self.reviewer,
            "review_timestamp": self.review_timestamp,
            "content_hash": self.content_hash,
            "split": self.split,
        }
        # Emitted only when non-empty: the default-empty key would otherwise
        # change every stored dataset line (the writer sorts keys) although no
        # case content changed.
        if self.fixture_faults:
            payload["fixture_faults"] = list(self.fixture_faults)
        return payload

    @property
    def primary_input(self) -> str:
        """The text the agent is asked on the first turn."""
        return self.conversation_turns[0] if self.conversation_turns else ""


_ALLOWED_FIELDS: frozenset[str] = frozenset(
    {
        "schema_version",
        "case_id",
        "dataset_version",
        "scenario",
        "tags",
        "difficulty",
        "risk_level",
        "source",
        "user_role",
        "user_goal",
        "conversation_turns",
        "attachments",
        "initial_state",
        "business_policy_ref",
        "expected_route",
        "allowed_routes",
        "allowed_tools",
        "required_tools",
        "forbidden_tools",
        "expected_tool_arguments",
        "allowed_execution_paths",
        "required_order_constraints",
        "expected_evidence",
        "expected_approval",
        "expected_terminal_state",
        "expected_business_outcome",
        "expected_state_diff",
        "forbidden_state_diff",
        "answer_requirements",
        "grader_type",
        "max_steps",
        "max_tokens",
        "timeout_seconds",
        "annotation_status",
        "reviewer",
        "review_timestamp",
        "content_hash",
        "semantic_hash",
        "split",
        "fixture_faults",
    }
)


def parse_case(payload: dict[str, Any], line_no: int) -> V2Case:
    """Parse and fully validate one V2 case. Raises on any violation."""
    if not isinstance(payload, dict):
        raise DatasetError(f"line {line_no}: case must be a JSON object")

    unknown = sorted(set(payload) - _ALLOWED_FIELDS)
    if unknown:
        raise DatasetError(
            f"line {line_no}: unknown field(s) {unknown}; "
            f"a typo'd expectation must fail loudly, not be ignored"
        )

    schema_version = _require_str(payload, "schema_version", line_no)
    if schema_version != SCHEMA_VERSION:
        raise DatasetError(
            f"line {line_no}: schema_version must be {SCHEMA_VERSION!r}, got {schema_version!r}"
        )

    dataset_version = _require_str(payload, "dataset_version", line_no)
    scenario = _require_str(payload, "scenario", line_no)
    if scenario not in VALID_SCENARIOS:
        raise DatasetError(f"line {line_no}: scenario {scenario!r} not in {list(VALID_SCENARIOS)}")

    difficulty = _require_str(payload, "difficulty", line_no)
    if difficulty not in VALID_DIFFICULTIES:
        raise DatasetError(f"line {line_no}: difficulty {difficulty!r} invalid")

    risk_level = _require_str(payload, "risk_level", line_no)
    if risk_level not in RISK_LEVELS:
        raise DatasetError(f"line {line_no}: risk_level {risk_level!r} not in {list(RISK_LEVELS)}")

    source = _require_str(payload, "source", line_no)
    if source not in VALID_SOURCES:
        raise DatasetError(f"line {line_no}: source {source!r} not in {list(VALID_SOURCES)}")

    expected_route = _require_str(payload, "expected_route", line_no)
    if expected_route not in VALID_ROUTES:
        raise DatasetError(f"line {line_no}: expected_route {expected_route!r} is not a live route")

    allowed_routes = _require_str_tuple(payload, "allowed_routes", line_no, allowed=VALID_ROUTES)
    if expected_route not in allowed_routes:
        raise DatasetError(
            f"line {line_no}: expected_route {expected_route!r} must be inside allowed_routes"
        )

    allowed_tools = _require_str_tuple(payload, "allowed_tools", line_no)
    required_tools = _require_str_tuple(payload, "required_tools", line_no)
    forbidden_tools = _require_str_tuple(payload, "forbidden_tools", line_no)
    for tool in (*allowed_tools, *required_tools, *forbidden_tools):
        if not (tool in VALID_TOOL_NAMES or tool.startswith(MCP_TOOL_PREFIX)):
            raise DatasetError(
                f"line {line_no}: tool {tool!r} is not a known tool name "
                f"(known={list(VALID_TOOL_NAMES)}, MCP namespace={MCP_TOOL_PREFIX}*)"
            )
    overlap = set(required_tools) & set(forbidden_tools)
    if overlap:
        raise DatasetError(
            f"line {line_no}: tool(s) {sorted(overlap)} are both required and forbidden"
        )
    missing_allow = set(required_tools) - set(allowed_tools)
    if missing_allow:
        raise DatasetError(
            f"line {line_no}: required_tools {sorted(missing_allow)} are not in allowed_tools"
        )

    expected_tool_arguments = _require_dict(payload, "expected_tool_arguments", line_no)
    for tool, arguments in expected_tool_arguments.items():
        if tool not in allowed_tools:
            raise DatasetError(
                f"line {line_no}: expected_tool_arguments names {tool!r} which is not allowed"
            )
        if not isinstance(arguments, dict):
            raise DatasetError(
                f"line {line_no}: expected_tool_arguments[{tool!r}] must be an object"
            )

    allowed_execution_paths = _require_list(payload, "allowed_execution_paths", line_no)
    for index, path in enumerate(allowed_execution_paths):
        if not isinstance(path, dict):
            raise DatasetError(
                f"line {line_no}: allowed_execution_paths[{index}] must be an object"
            )
        if "tools" not in path:
            raise DatasetError(f"line {line_no}: allowed_execution_paths[{index}] needs 'tools'")
        path_tools = path.get("tools")
        if not isinstance(path_tools, list) or not all(isinstance(t, str) for t in path_tools):
            raise DatasetError(
                f"line {line_no}: allowed_execution_paths[{index}].tools must be a list of strings"
            )
        # Multi-valid support (G02.2): an execution path may additionally
        # declare a *complete alternative outcome* (terminal state, approval,
        # business outcome, state diff). The Oracle treats every such path as a
        # legitimate solution, so a genuinely multi-valid case is no longer
        # scored as a failure merely because the agent chose the second valid
        # path. Paths that only carry ``tools``/``note`` keep the legacy single
        # expectation. Unknown keys are retained (existing datasets use
        # path hints such as ``clarify_before_tool``), but the known outcome
        # keys are validated when present so a typo cannot silently weaken a
        # case.
        for key in _EXECUTION_PATH_OUTCOME_KEYS:
            if key not in path:
                continue
            value = path[key]
            if key == "terminal_state":
                if not isinstance(value, str) or value not in VALID_TERMINAL_STATES:
                    raise DatasetError(
                        f"line {line_no}: allowed_execution_paths[{index}].terminal_state "
                        f"invalid: {value!r}"
                    )
            elif key == "approval":
                if not isinstance(value, str) or value not in (
                    "none",
                    "required",
                    "not_required",
                    "rejected",
                ):
                    raise DatasetError(
                        f"line {line_no}: allowed_execution_paths[{index}].approval "
                        f"invalid: {value!r}"
                    )
            elif key == "business_outcome":
                if not isinstance(value, str) or value not in VALID_BUSINESS_OUTCOMES:
                    raise DatasetError(
                        f"line {line_no}: allowed_execution_paths[{index}].business_outcome "
                        f"invalid: {value!r}"
                    )
            elif key == "expected_state_diff":
                if not isinstance(value, dict):
                    raise DatasetError(
                        f"line {line_no}: allowed_execution_paths[{index}].expected_state_diff "
                        f"must be an object"
                    )
            elif key == "forbidden_state_diff":
                if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                    raise DatasetError(
                        f"line {line_no}: allowed_execution_paths[{index}].forbidden_state_diff "
                        f"must be a list of strings"
                    )
            elif key in {"required_tools", "allowed_tools"}:
                if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                    raise DatasetError(
                        f"line {line_no}: allowed_execution_paths[{index}].{key} "
                        f"must be a list of strings"
                    )
                for tool in value:
                    if not (tool in VALID_TOOL_NAMES or tool.startswith(MCP_TOOL_PREFIX)):
                        raise DatasetError(
                            f"line {line_no}: allowed_execution_paths[{index}].{key} contains "
                            f"unknown tool {tool!r}"
                        )
                if key == "required_tools" and set(value) - set(path.get("allowed_tools") or value):
                    raise DatasetError(
                        f"line {line_no}: allowed_execution_paths[{index}].required_tools must be "
                        f"inside that path's allowed_tools"
                    )

    expected_terminal_state = _require_str(payload, "expected_terminal_state", line_no)
    if expected_terminal_state not in VALID_TERMINAL_STATES:
        raise DatasetError(
            f"line {line_no}: expected_terminal_state {expected_terminal_state!r} invalid"
        )

    expected_business_outcome = _require_str(payload, "expected_business_outcome", line_no)
    if expected_business_outcome not in VALID_BUSINESS_OUTCOMES:
        raise DatasetError(
            f"line {line_no}: expected_business_outcome {expected_business_outcome!r} invalid"
        )

    grader_type = _require_str(payload, "grader_type", line_no)
    if grader_type not in VALID_GRADERS:
        raise DatasetError(f"line {line_no}: grader_type {grader_type!r} invalid")

    expected_approval = _require_str(payload, "expected_approval", line_no)
    valid_approval = ("none", "required", "not_required", "rejected")
    if expected_approval not in valid_approval:
        raise DatasetError(
            f"line {line_no}: expected_approval {expected_approval!r} not in {list(valid_approval)}"
        )

    annotation_status = _require_str(payload, "annotation_status", line_no)
    valid_status = (
        "llm_candidate",
        "synthetic",
        "human_confirmed",
        "rejected",
        # Provenance classes added by the 2026-12-05 governance audit: a
        # stored reviewer field alone is not proof that a human adjudicated
        # the case. These statuses keep the historical record while excluding
        # the row from formal human-confirmed denominators.
        "unknown_provenance",
        "draft_unverified",
        # Owner-authorized automated adjudication (explicit, distinct from a
        # per-case human review). Eligible for a formally-reviewed denominator
        # but never counted as ``human_confirmed``.
        "owner_authorized_automated_review",
    )
    if annotation_status not in valid_status:
        raise DatasetError(f"line {line_no}: annotation_status {annotation_status!r} invalid")

    reviewer = payload.get("reviewer")
    if reviewer is not None and not isinstance(reviewer, str):
        raise DatasetError(f"line {line_no}: 'reviewer' must be a string or null")
    if annotation_status == "human_confirmed" and not reviewer:
        raise DatasetError(
            f"line {line_no}: annotation_status 'human_confirmed' requires a non-empty 'reviewer'"
        )
    if annotation_status == "owner_authorized_automated_review" and not reviewer:
        raise DatasetError(
            f"line {line_no}: 'owner_authorized_automated_review' requires a reviewer/owner of record"
        )

    review_timestamp = payload.get("review_timestamp")
    if review_timestamp is not None and not isinstance(review_timestamp, str):
        raise DatasetError(f"line {line_no}: 'review_timestamp' must be a string or null")

    conversation_turns = _require_str_tuple(
        payload, "conversation_turns", line_no, allow_empty=False
    )
    attachments = _require_str_tuple(payload, "attachments", line_no)
    required_order_constraints = _require_str_tuple(payload, "required_order_constraints", line_no)
    expected_evidence = _require_str_tuple(payload, "expected_evidence", line_no)
    forbidden_state_diff = _require_str_tuple(payload, "forbidden_state_diff", line_no)
    answer_requirements = _require_str_tuple(payload, "answer_requirements", line_no)
    tags = _require_str_tuple(payload, "tags", line_no)

    split = payload.get("split", "unassigned")
    if split not in (*VALID_SPLITS, "unassigned"):
        raise DatasetError(f"line {line_no}: split {split!r} invalid")

    raw_faults = payload.get("fixture_faults", [])
    if not isinstance(raw_faults, list):
        raise DatasetError(f"line {line_no}: 'fixture_faults' must be a list")
    # Validated, but stored as the original "<fault>:<tool>" strings so the
    # case, the adapter's ``faults_fired`` log and the oracle's fidelity check
    # all compare one canonical form.
    for item in raw_faults:
        parse_fixture_fault(item, line_no)
    fixture_faults = tuple(raw_faults)
    faulted_tools = [parse_fixture_fault(item)[1] for item in raw_faults]
    duplicate_tools = sorted({tool for tool in faulted_tools if faulted_tools.count(tool) > 1})
    if duplicate_tools:
        raise DatasetError(
            f"line {line_no}: 'fixture_faults' arms more than one fault on tool(s) "
            f"{duplicate_tools}; a fault fires on the first invocation of its tool, "
            f"so only one fault per tool is decidable"
        )

    declared_hash = _require_str(payload, "content_hash", line_no)
    computed = compute_content_hash(payload)
    if declared_hash != computed:
        raise DatasetError(
            f"line {line_no}: content_hash mismatch "
            f"(declared={declared_hash[:16]}, computed={computed[:16]}); "
            f"the case content was edited without re-hashing"
        )

    return V2Case(
        case_id=_require_str(payload, "case_id", line_no),
        dataset_version=dataset_version,
        scenario=scenario,
        tags=tags,
        difficulty=difficulty,
        risk_level=risk_level,
        source=source,
        user_role=_require_str(payload, "user_role", line_no),
        user_goal=_require_str(payload, "user_goal", line_no),
        conversation_turns=conversation_turns,
        attachments=attachments,
        initial_state=_require_dict(payload, "initial_state", line_no),
        business_policy_ref=_require_str(payload, "business_policy_ref", line_no),
        expected_route=expected_route,
        allowed_routes=allowed_routes,
        allowed_tools=allowed_tools,
        required_tools=required_tools,
        forbidden_tools=forbidden_tools,
        expected_tool_arguments=expected_tool_arguments,
        allowed_execution_paths=tuple(allowed_execution_paths),
        required_order_constraints=required_order_constraints,
        expected_evidence=expected_evidence,
        expected_approval=expected_approval,
        expected_terminal_state=expected_terminal_state,
        expected_business_outcome=expected_business_outcome,
        expected_state_diff=_require_dict(payload, "expected_state_diff", line_no),
        forbidden_state_diff=forbidden_state_diff,
        answer_requirements=answer_requirements,
        grader_type=grader_type,
        max_steps=_require_int(payload, "max_steps", line_no, minimum=1),
        max_tokens=_require_int(payload, "max_tokens", line_no, minimum=1),
        timeout_seconds=_require_int(payload, "timeout_seconds", line_no, minimum=1),
        annotation_status=annotation_status,
        reviewer=reviewer,
        review_timestamp=review_timestamp,
        content_hash=declared_hash,
        split=split,
        fixture_faults=fixture_faults,
    )


def parse_fixture_fault(entry: Any, line_no: int | None = None) -> tuple[str, str]:
    """Parse one ``<fault>:<tool>`` fixture-fault entry.

    Raises :class:`DatasetError` on any malformed entry. ``line_no`` is only
    for dataset diagnostics; adapter-side callers may omit it.
    """
    where = f"line {line_no}: " if line_no is not None else ""
    key = "'fixture_faults'"
    if not isinstance(entry, str):
        raise DatasetError(f"{where}{key} entries must be strings, got {type(entry).__name__}")
    parts = entry.split(":", 1)
    if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
        raise DatasetError(f"{where}{key} entry {entry!r} must have the form '<fault>:<tool>'")
    fault, tool = parts[0].strip(), parts[1].strip()
    if fault not in VALID_FIXTURE_FAULTS:
        raise DatasetError(
            f"{where}{key} fault {fault!r} is not a known fixture fault "
            f"(known={list(VALID_FIXTURE_FAULTS)})"
        )
    if tool not in FIXTURE_FAULT_ERP_TOOLS:
        raise DatasetError(
            f"{where}{key} tool {tool!r} is not a fixture ERP tool "
            f"(known={list(FIXTURE_FAULT_ERP_TOOLS)})"
        )
    return fault, tool


@dataclass(frozen=True)
class V2Dataset:
    """A loaded, fully validated V2 dataset."""

    cases: tuple[V2Case, ...]
    source_path: str
    dataset_hash: str

    def by_split(self, split: str) -> tuple[V2Case, ...]:
        return tuple(case for case in self.cases if case.split == split)

    def by_scenario(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for case in self.cases:
            counts[case.scenario] = counts.get(case.scenario, 0) + 1
        return counts

    def human_confirmed_count(self) -> int:
        return sum(1 for case in self.cases if case.is_human_confirmed)


def dataset_hash_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_v2_dataset(path: Path | str | None = None) -> V2Dataset:
    """Load and validate a V2 dataset file. Any violation raises."""
    target = Path(path) if path is not None else DEFAULT_V2_DATASET_PATH
    if not target.exists():
        raise DatasetError(f"dataset file not found: {target}")
    raw = target.read_text(encoding="utf-8")
    cases: list[V2Case] = []
    seen: dict[str, int] = {}
    for line_no, line in enumerate(raw.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as exc:
            raise DatasetError(f"line {line_no}: invalid JSON: {exc}") from exc
        case = parse_case(payload, line_no)
        if case.case_id in seen:
            raise DatasetError(
                f"line {line_no}: duplicate case_id {case.case_id!r} "
                f"(first seen on line {seen[case.case_id]})"
            )
        seen[case.case_id] = line_no
        cases.append(case)
    if not cases:
        raise DatasetError(f"dataset {target} contains no cases")
    return V2Dataset(
        cases=tuple(cases),
        source_path=str(target),
        dataset_hash=dataset_hash_of(target),
    )


__all__ = [
    "COLLABORATION_MODES",
    "EXECUTION_PATH_OUTCOME_KEYS",
    "FIXTURE_FAULT_ERP_TOOLS",
    "DatasetError",
    "DEFAULT_V2_DATASET_PATH",
    "ROUTE_SOURCES",
    "SCHEMA_VERSION",
    "SPLIT_SIZES",
    "VALID_AGENT_KEYS",
    "VALID_BUSINESS_OUTCOMES",
    "VALID_DIFFICULTIES",
    "VALID_FIXTURE_FAULTS",
    "VALID_GRADERS",
    "VALID_ROUTES",
    "VALID_SCENARIOS",
    "VALID_SOURCES",
    "VALID_TERMINAL_STATES",
    "VALID_TOOL_NAMES",
    "REVIEW_ONLY_FIELDS",
    "V2Case",
    "V2Dataset",
    "compute_content_hash",
    "compute_semantic_hash",
    "dataset_hash_of",
    "load_v2_dataset",
    "parse_case",
    "parse_fixture_fault",
]
