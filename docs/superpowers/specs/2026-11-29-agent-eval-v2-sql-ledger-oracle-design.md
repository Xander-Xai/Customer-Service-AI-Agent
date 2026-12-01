# Agent Eval V2 — Isolated SQL Ledger Oracle Design

> **HISTORICAL SPEC SNAPSHOT (2026-11-29)**
> 这是带日期的设计快照，**不是当前架构权威**。

## Status

Draft for review. This is the next Phase 3 L3 slice. It validates the
durable governance ledgers used by the real graph under a per-trial local SQL
database; it does not establish production database or ERP acceptance.

## Goal

Replace process-memory receipt/approval assertions with independent reads of
the SQL rows written by the actual V2 graph's `ApprovalService`,
`SideEffectStore` and human-handoff service. Missing required evidence must
never be interpreted as a known absence or a pass.

## Architecture

1. Add a per-trial `SqlEvaluationStore` backed by a fresh SQLAlchemy SQLite
   engine and the repository's existing ORM models. Create only the tables
   needed for `HumanApproval`, `ToolSideEffect`, `HandoffTicket`,
   `HandoffMessage` and `HandoffEvent`.
2. Before each trial's graph call, temporarily install services backed by that
   trial's `session_factory`: `ApprovalService`, `SideEffectStore` and
   `HandoffService`. Save and restore their prior process defaults in a
   `finally`-safe context manager. The graph and production service
   implementations stay unchanged.
3. After graph execution and before closing the isolated store, snapshot only
   the SQL facts needed by the case, scoped to its stable `thread_id` (the
   graph uses per-turn `run_id`s). Store this bounded fact projection on the
   trajectory. Do not serialize full proposals, approval decisions, tool
   arguments or raw customer text from SQL rows.
4. Have `BusinessOracle` prefer the trajectory's SQL fact snapshot for
   approvals, side-effect ledger counts and handoff status. Keep order/product
   reads on the existing synthetic fixture ERP path; no SQL order database is
   claimed in this slice.
5. Define known empty facts explicitly: zero matching side-effect rows and zero
   approval rows are known absences. A query error or unsupported/missing
   required fact remains unknown and fails its required evidence check; it must
   not be mapped to zero or `None`-means-no-conflict.

## Fact projection

- `human_approvals`: per-thread rows summarized as `{status, action, count}`;
  the expected required-approval case must observe the matching `PENDING`
  action in SQL, not just a graph interrupt.
- `tool_side_effects.<tool>`: count of actual SQL ledger rows for the thread
  and tool, including pending/failed/succeeded claims;
  `tool_side_effects.<tool>.succeeded` counts succeeded rows. A deferred HITL
  proposal should not create a side-effect claim.
- `approvals.created`: count of persisted approval rows for the thread.
- `handoff_status`: normalized durable handoff status for the session's ticket
  (`OPEN` projects to `requested`; no ticket is known absence only when the SQL
  query completed successfully).
- `order.<id>` / fixture state facts continue to come from the synthetic ERP
  adapter; they are not presented as SQL-backed business evidence.

## Failure and isolation rules

- Store creation, table setup, service installation, fact query and restoration
  errors fail closed. Never silently use the host's `data/csai.db` as a fallback.
- Each trial uses its own SQLite database; no evaluation ledger row survives
  the trial and parallel trials cannot share mutable singleton services.
- The SQL oracle uses the same actual ORM models and service writes as the
  application. Its query/read path is independent of the graph's `pending_actions`,
  `approval_results`, LLM response and `EvaluationEnvironment` receipt counters.
- This is local SQLite integration evidence. It does not prove PostgreSQL
  concurrency, process crash durability, real ERP state changes, payment
  settlement or external exactly-once behavior.

## Acceptance criteria

- A required-approval trajectory passes only with the matching persisted SQL
  `HumanApproval` row; deleting that row makes the oracle fail.
- A deferred proposal has no `ToolSideEffect` row; an injected persisted row is
  detected even if trajectory receipts claim no side effect.
- A trajectory claiming a successful side-effect call must have a corresponding
  succeeded SQL ledger row; a missing row fails critically.
- Forbidden approvals and side effects pass only when SQL queries successfully
  establish zero rows; unavailable or malformed SQL evidence is not a pass.
- Handoff status is read from a persisted `HandoffTicket`, scoped by session.
- Two trial stores are isolated: rows written in one are absent from the other.
- The trajectory and final artifact include a bounded SQL evidence summary and
  its source label; no raw proposals or SQL connection details are serialized.
- Existing Oracle tests, V2 dataset audit, targeted lint and documentation audit
  pass. No provider smoke runs without explicit authorization.
- `docs/reference/agent-evaluation.md` distinguishes fixture ERP facts from
  SQL-backed governance evidence and states the SQLite/production boundary.

## Out of scope

- SQL-backed orders/products or conversion of the synthetic fixture ERP.
- Live PostgreSQL service acceptance, concurrency/fault injection, production
  ERP, real refunds/notifications, or deployment/UAT validation.
- Changes to `AgentRun`, checkpoint, approval state machine or side-effect
  ledger semantics.
