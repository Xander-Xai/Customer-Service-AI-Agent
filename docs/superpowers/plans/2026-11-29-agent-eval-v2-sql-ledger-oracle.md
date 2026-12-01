# Agent Eval V2 SQL Ledger Oracle Implementation Plan

> **HISTORICAL PLAN SNAPSHOT (2026-11-29)**
> 这是带日期的设计/实施计划，记录作者当时的工作单，**不是当前架构权威**。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ground V2 approval, side-effect and handoff checks in per-trial SQL rows written by the actual Runtime services, and fail closed when required facts are unavailable.

**Architecture:** Create an isolated SQLAlchemy SQLite store per real-graph trial using the existing ORM models. Temporarily inject its session factory into the actual ApprovalService, SideEffectStore and HandoffService defaults, then snapshot bounded SQL facts by stable thread/session ID before closing the store. BusinessOracle consumes that snapshot for durable governance facts and retains the synthetic fixture ERP as the source for order/product facts.

**Tech Stack:** Python 3.10+, SQLAlchemy ORM, SQLite `StaticPool`, existing Runtime services and pytest.

---

## File Map

- Create `evaluation/agent_eval/v2_sql_evidence.py`: isolated engine, session factory, service-default context manager and bounded SQL fact reader.
- Modify `evaluation/agent_eval/v2_trajectory.py`: add the SQL evidence snapshot field and serialization.
- Modify `scripts/evaluate_agent_v2.py`: create/install per-trial store, snapshot SQL facts before cleanup, and pass the evidence into the trajectory.
- Modify `evaluation/agent_eval/v2_oracle.py`: prefer SQL facts for durable keys and fail closed on unknown expected/forbidden facts.
- Modify `evaluation/agent_eval/v2_env.py`: define known empty values for memory-backed test facts and keep fixture business reads explicit.
- Modify `tests/unit/test_agent_eval_v2_env.py`: known empty-fact and read-only fixture state contracts.
- Create `tests/unit/test_agent_eval_v2_sql_evidence.py`: real ORM table writes/reads, row scoping, isolation and default restoration.
- Modify `tests/unit/test_agent_eval_v2_oracle.py`: SQL-backed approval/ledger facts and missing-fact negative controls.
- Modify `tests/unit/test_agent_eval_v2_harness.py`: trajectory SQL evidence serialization and store lifecycle contract.
- Modify `docs/reference/agent-evaluation.md`: evidence sources, SQLite semantics and production boundary.
- Modify `docs/reference/current-state.md` and `docs/production-readiness.md`: current approval and partial L3 evidence status.

## Task 1: Build an isolated SQL evidence store

**Files:**
- Create: `evaluation/agent_eval/v2_sql_evidence.py`
- Create: `tests/unit/test_agent_eval_v2_sql_evidence.py`

- [x] **Step 1: Write SQLite integration tests** using real ORM services for `HumanApproval`, `ToolSideEffect`, `HandoffTicket`, `HandoffMessage` and `HandoffEvent`; verify thread scoping and total/succeeded ledger rows.
- [x] **Step 2: Run `pytest -q tests/unit/test_agent_eval_v2_sql_evidence.py`** before implementation; collection failed because the SQL evidence module did not exist.
- [x] **Step 3: Implement `SqlEvaluationStore`** with an in-memory SQLite engine using `StaticPool`, a per-store `sessionmaker`, only the required ORM tables, `snapshot_facts(thread_id, keys)` and `close()`. Known empty table queries return 0 or a `status: NONE` summary; query errors return unknown evidence plus a bounded error code.
- [x] **Step 4: Implement the service context manager** with exact singleton restore in `finally`; a process lock rejects overlapping SQL-backed trial contexts.
- [x] **Step 5: Run the SQL evidence tests**; actual ApprovalService/SideEffectStore/HandoffService writes are read from ORM tables, stores are isolated, SQL table failure remains unknown, and defaults restore after normal exit and exceptions.

## Task 2: Attach a per-trial SQL snapshot to the real graph trajectory

**Files:**
- Modify: `evaluation/agent_eval/v2_trajectory.py`
- Modify: `scripts/evaluate_agent_v2.py`
- Modify: `tests/unit/test_agent_eval_v2_harness.py`
- Modify: `tests/unit/test_agent_eval_v2_sql_evidence.py`

- [x] **Step 1: Add a serialization test** for bounded SQL facts and source metadata; assert no SQL URL or proposal text is included.
- [x] **Step 2: Run the trajectory and trial-path tests**; they verify `sql_evidence` serialization and the SQL store lifecycle in `V2Harness.run_case` with a controlled graph driver.
- [x] **Step 3: Add `sql_evidence`** to `Trajectory`. Each `run_case` creates an isolated store, installs real service defaults, executes the graph and snapshots expected/forbidden facts by `thread_id`.
- [x] **Step 4: Capture the SQL snapshot before store close** with a fixed source label, bounded values and read errors; setup failures raise rather than use the host database.
- [x] **Step 5: Run harness/SQL tests**; actual service writes are visible to the trial snapshot, independent stores do not share rows, and concurrent installation is rejected.

## Task 3: Make Oracle state checks source-aware and fail closed

**Files:**
- Modify: `evaluation/agent_eval/v2_oracle.py`
- Modify: `evaluation/agent_eval/v2_env.py`
- Modify: `tests/unit/test_agent_eval_v2_oracle.py`
- Modify: `tests/unit/test_agent_eval_v2_sql_evidence.py`

- [x] **Step 1: Add Oracle tests** for a persisted pending approval, missing approval evidence, zero side-effect rows, unexpected side-effect rows, missing SQL tables, and successful tool receipts without a succeeded ledger row.
- [x] **Step 2: Run Oracle tests**; assert contradictory/missing SQL facts fail rather than pass.
- [x] **Step 3: Prefer SQL evidence** for approvals, side-effect counts/status and handoff; retain fixture ERP reads for order facts. A successful side-effect call requires a succeeded ledger row.
- [x] **Step 4: Make missing expected-state facts major failures and missing forbidden-state facts critical failures** in the SQL evidence lane; only explicit `False`/zero establishes absence.
- [x] **Step 5: Run Oracle and SQL tests**; 28 targeted tests pass, including known-zero, SQL query-failure and missing-ledger negatives.

## Task 4: Document scope and verify the L3 slice

**Files:**
- Modify: `docs/reference/agent-evaluation.md`
- Modify: `docs/reference/current-state.md`
- Modify: `docs/production-readiness.md`

- [x] **Step 1: Document** SQL-backed governance evidence and distinguish it from in-memory synthetic order fixtures, PostgreSQL and production ERP.
- [x] **Step 2: Run `pytest -q tests/unit/test_agent_eval_v2*.py`**; 123 passed.
- [x] **Step 3: Run targeted Ruff, `make eval-dataset-audit`, and `make audit-docs`**; changed files pass Ruff; dataset audit is PASS; docs audit is OK.
- [x] **Step 4: Check provider authorization presence**; `AGENT_EVAL_REAL_PROVIDER_AUTHORIZED` is not set, so no provider smoke/external request was made.

## Boundaries

- No database migrations or changes to Runtime state-machine/idempotency semantics.
- No SQL order/product world, real ERP, real refunds, real notifications, production PostgreSQL, Judge calibration, frozen-test or A/B/C runs.
- Do not claim production validation or exactly-once behavior.
- Do not commit or push unless explicitly requested.
