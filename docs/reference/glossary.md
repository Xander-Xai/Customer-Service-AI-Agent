# Glossary

One-line canonical definitions for this repository. When a definition conflicts with implementation, the source code and `docs/reference/current-state.md` take precedence.

| Term | Definition |
|---|---|
| **AgentRun** | Durable PostgreSQL record in `agent_runs` that is the single source of truth for an asynchronous execution lifecycle, status, lease, and retry attempts. |
| **Fast Path** | Synchronous inline execution (`POST /api/chat` and `/api/chat/stream`) used for low-latency, read-only requests without queuing a Celery worker. |
| **Durable Path** | Asynchronous queued execution (`POST /api/runs` → Celery worker → PostgreSQL checkpoint + Redis lock) used for long-running or side-effecting tasks. |
| **Checkpoint** | LangGraph persisted state snapshot in PostgreSQL keyed by thread ID and `episode_run_id`, enabling resume from `next` after interruption or worker restart. |
| **Thread Lock** | Per-thread Redis lease lock (`agent:thread-lock:{thread_id}`) that serializes concurrent execution on the same conversation thread. |
| **Side-Effect Ledger** | Durable table (`tool_side_effects`) tracking atomic claims and execution receipts by `operation_key` to suppress duplicate application-level calls (does not guarantee external ERP exactly-once). |
| **HITL Approval** | Human-in-the-loop pre-execution gate that extracts high-risk actions into `pending_actions` and pauses via LangGraph `interrupt()`; `WAITING_APPROVAL` is not completed execution. |
| **Handoff Ticket** | Persistent support ticket lifecycle (`OPEN` → `CLAIMED` → messages → `CLOSED`/`REOPEN`) used when a customer requests human agent takeover, distinct from HITL approval. |
| **TaskEpisode Projection** | Read-only diagnostic projection (`runtime/task_episode.py::read_task_episode`) summarizing run, approval, and side-effect receipt references with `execution_authorized=false`. |
| **ResponseAgent** | Deterministic postprocessing node that performs cleanup, rule-based quality checks, evidence claim guards, cache eligibility, and event emission (not an autonomous LLM agent). |
| **ToolRegistry** | Unified registry governing Function Calling, local tools, and read-only MCP tool adapters under shared risk, timeout, and receipt boundaries. |
| **Routing-first Orchestration** | LangGraph control flow that classifies intent first, selects single-specialist routing when possible, and falls back to static parallel or fixed supervisor-worker fan-out only when needed. |
| **Oracle Pass (`business_success_rate`)** | Percentage of evaluation trials passing all deterministic Oracle checks; distinct from actual business completion (`business_completed`). |
| **Business Completed** | Stricter evaluation flag requiring expected business state, verified side-effect/approval receipts, and excluding degraded or `requires_human` outcomes. |
| **Exposed Regression Set** | Evaluation cases previously inspected or iterated against during fixes; results do not establish blind-test generalization. |
| **Provenance Status** | Label stating whether evaluation inputs/labels can be reproduced from repository evidence (e.g., `human_confirmed`, `OWNER_AUTHORIZED_AUTOMATED_REVIEW`, `unknown_provenance`). |
| **Public Boundary (`PUBLIC_ENGINEERING`)** | Classification required for every tracked file in this public repository; excludes credentials, real customer/ERP data, and private career documents (`scripts/check_public_repository_boundary.py`). |
| **NOT_RUN / NOT_MEASURED / NOT_VERIFIED** | Explicit status markers used whenever an experiment, metric, or environment gate lacks reproducible receipt evidence. |
