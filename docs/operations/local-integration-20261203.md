# Local Full-Integration Configuration (2026-12-03)

Status: read-only audit of the **existing** repository wiring; no capability was
added. This document records what is implemented, what is wired, and what was
actually verified at the snapshot below. It is not an architecture change and
does not prove production or enterprise readiness.

- `verified_at_utc`: `2026-12-03T19:51:58Z` (host local time `+08:00` → 2026-12-04 ~03:51)
- Repo HEAD: `7065afa8edd05ed8d853d7534c10526711d6bdf3` (`main`, dirty worktree)
- Frozen background job left untouched: `artifacts/eval/final-20261203/17-final-frozen-20261203/`
  (driver log shows `quality60v2 rc=1`, then `START stability30` running)

## 1. Verified environment facts (corrects the task brief)

The task brief assumed "native PostgreSQL:5432 and Redis:6379 are live; Docker
daemon is unreachable". **The opposite was observed at this snapshot**, so the
task brief's premise is not used below:

| Claim | Verified result | Evidence |
|---|---|---|
| Docker daemon unreachable | **Reachable** | `docker info` → OK; `/var/run/docker.sock` present |
| Host `127.0.0.1:5432` / `:6379` live natively | **Closed on the host** | bounded `/dev/tcp` probe → CLOSED; `ss -ltnp` shows no 5432/6379 listener |
| PG/Redis available at all | Yes, **inside containers only** | `docker ps` → `customer-service-postgres`, `customer-service-redis` Up/healthy, but `docker port` is empty (no host publish) |
| A full stack is running | Yes, **project `phase1test`** | `docker ps`; launched from a sibling checkout outside this repo with a temporary compose override (not this dirty worktree) |
| Host `127.0.0.1:8000` is this app | No | it is `gaobao-eval-lite-api`; this stack is reached via Nginx `:18081`/`:18444` |

Consequence for the native fallback: host-published PostgreSQL/Redis are **not
available now**. The native path is documented in §3 but is **BLOCKED/UNVERIFIED**
until a host PG/Redis is actually started. Nothing was installed or started.

Current repo-local profile: the root `.env` is byte-identical to `.env.test`
(`diff` empty) → `SESSION_STORAGE_BACKEND=memory`,
`LANGGRAPH_CHECKPOINT_BACKEND=memory`, `AGENT_RUN_DISPATCH=inline`,
`DATABASE_URL=` (SQLite), `DEV_MODE=true`. So `make dev` is the **test profile**,
not full integration. `.env` is git-ignored.

Health of the running `phase1test` app (`curl -k https://127.0.0.1:18444/api/health`):
`status: unhealthy`, but the infrastructure components are healthy —
`langgraph_checkpoint.backend=postgres status=healthy`, `redis.connected=true`,
`qdrant.connected=true`, `database.connected=true`, `agent_execution.mode=queued`.
The `unhealthy` verdict is the LLM component: `key_usable=false`,
`implementation=RuleBasedLLM`, `degraded=true` (placeholder key). Provider
readiness is therefore **not** verified for the live app.

## 2. Capability matrix

Legend: **Impl** = code exists; **Wired** = compose/Make/config; **Run now** =
observed runnable at this snapshot; **Default**: `on`/`off`/value.

| Capability | Impl | Wired | Default | Run now | Notes |
|---|---|---|---|---|---|
| MiniMax-3.1-Flash model | Yes, as **eval profile `D_minimax`** | `scripts/evaluate_agent_v2.py`, `evaluation/agent_eval/v2_judge.py`, `scripts/eval_preflight.py` | off (requires explicit authorization) | Partial | Eval harness only; app default is `Qwen/Qwen3-8B` @ siliconflow. Live app LLM degraded (placeholder key). |
| LangGraph Agent | Yes | `core/graph_builder.py`, container | on | Yes (degraded LLM) | Graph runs; `check_cache` entry node guarded (see cache). |
| PostgreSQL checkpoint | Yes (`AsyncPostgresSaver`) | compose `app`/`worker`/`beat`, `core/checkpointer.py` | `postgres` in compose | **Yes** | Health shows `backend=postgres, status=healthy`. Requires PG reachable. |
| Redis | Yes | compose `redis`; session/lock/broker | compose `redis` | **Yes** | Health `connected=true`. Container-internal only (no host port). |
| Celery worker + beat | Yes | compose `worker`, `beat`; `runtime.celery_app` | on | **Yes** | `phase1test-worker-1` / `-beat-1` Up (healthy). |
| Session Memory | Yes (`EnhancedSessionManager`) | compose `SESSION_STORAGE_BACKEND=redis` | `redis` (compose) / `memory` (root `.env`) | Yes | Depends on selected env. |
| Real RAG dependencies | Yes (Qdrant + embedding/reranker) | compose `qdrant`; `rag/embedding_factory.py`, `rag/local_provider.py` | Qdrant on; **embed/rerank=`local`** | Qdrant yes; real-provider RAG no | Compose defaults to deterministic local embed/rerank to stay hermetic. Remote providers + corpus import (`make rag-eval-import`) required for "real"; not verified here. |
| Response cache | Yes (L1 Redis / L2 Qdrant / L3 Jaccard) | `core/container.py`, `cache/response_cache.py` | fallback **off** (`CACHE_FALLBACK_ENABLED=false`) | Dev/test only | `cache/cache_policy.py:274` disables the graph path unless `DEV_MODE`; durable runs/multimodal/approvals/tool results also bypass. **Not in production graph path by design.** |
| Synthetic HITL approval | Yes (gate + staging tools) | compose `HITL_ENABLED=true`; `tools/hitl_staging_tools.py` | gate on; staging write tools **off** (`HITL_STAGING_TOOLS_ENABLED=false`) | Path not exercised now | Live container has staging tools `false` and no high-risk tool list, so there is no registered write tool to approve. Enable explicitly to exercise `interrupt→approve→resume`. |
| Synthetic ERP | Yes (`ERP_MODE=mock`) | `erp/factory.py`, `tools/erp_tools.py` | `mock` | Yes | ERP tools are **query-only**; no real ERP write path exists. |
| Local MCP server | Yes (stdio subprocess) | `protocol-init` generates `MCP_SERVERS` → `tools/readonly_mcp_product_documents.py` | on in compose (`MCP_ENABLED=true`) | Config verified; live tool call not verified | No separate MCP *service*; it is a per-call stdio child. Live PID1 env contains the MCP allowlist + SHA-256. `make test-mcp` / `make mcp-verify` cover the contract with a local fake server. |
| Local A2A peer | Yes | compose `a2a-peer` (`integrations.a2a_policy.business_server`) | on in compose (synthetic) | **Yes** | `phase1test-a2a-peer-1` Up (healthy); internal HTTP bridge on a private network, no host port. |
| Metrics | Yes (Prometheus/Grafana/Alertmanager) | base compose services; `api/routes/monitoring.py` `/metrics`, `/metrics/prometheus` | on in base compose | Containers Up | Prometheus requires `make monitoring-token` (fail-closed). Prometheus not host-published; Grafana host `13000`, Alertmanager `19093` in the running stack. No scrape/alert evaluation was performed. |
| Trace | Yes (optional OTel) | `deploy/compose/docker-compose.otel.yml`; `core/tracing.py`, `core/telemetry.py` | **off** (`OPENTELEMETRY_ENABLED=false`) | Not enabled here | **Levels must stay separate**: application-level semantic tracing is **IMPLEMENTED / LOCALLY VERIFIED** (`csai.agent.execute`, `csai.agent.execute.resume`, `csai.llm.chat_completion`, `csai.rag.retrieve`, `csai.tool.execute` are wired and unit-tested); a live OTLP collector export is **NOT_VERIFIED** in this run (overlay is traces-only, debug exporter); a persistent/queryable trace backend and production propagation are **NOT_VERIFIED**. |
| Performance / token metering | Yes | `core/token_tracker.py`; `Makefile perf-evidence`, `benchmark`; eval `09-usage-probe`, `10-ttft`, `11-concurrency` | off/manual | Not run here | Real numbers remain `NOT_VERIFIED` per `docs/reference/current-state.md`. |

Compose overlays are **files**, not Compose `profiles:` (grep finds no
`profiles:` key): base `docker-compose.yml` always starts app/worker/beat/
postgres/redis/qdrant/prometheus/grafana/alertmanager/nginx/protocol-init/
metrics-init/a2a-peer; `prod`, `monitoring`, `otel`, `scale`, `canary`,
`override` are additive files.

Make targets (verified present): `dev`, `dev-docker`, `prod`, `prod-down`,
`prod-build`, `runtime-e2e`, `runtime-chaos`, `runtime-verify`,
`runtime-delivery`, `mcp-verify`, `test-mcp`, `monitoring-up`,
`otel-collector-up/down`, `perf-evidence`, `benchmark`, eval targets.
**Absent**: `up`, `down`, `a2a`, `load`/`loadtest`, `perf-load`.

## 3. Reproducible startup

### 3a. Docker path (works now; full integration)

The base compose starts the whole stack and requires three hard-fail secrets
(`POSTGRES_PASSWORD`, `ADMIN_PASSWORD`, `GRAFANA_PASSWORD`) plus TLS material and
a monitoring scrape token. Process env overrides `.env` (`load_dotenv(override=False)`),
so export the full-integration values explicitly — do **not** rely on the current
root `.env` (it is the test profile).

```bash
# Full-integration knobs (shell env wins over .env)
export POSTGRES_PASSWORD=... ADMIN_PASSWORD=... GRAFANA_PASSWORD=...
export JWT_SECRET=... SESSION_TOKEN_SECRET=... API_KEY=... API_KEY_ENABLED=true
export OPENAI_API_KEY=...            # placeholder is allowed only with DEV_MODE=true (degraded)
export DATABASE_URL="postgresql://csai:${POSTGRES_PASSWORD}@postgres:5432/csai"
export SESSION_STORAGE_BACKEND=redis
export LANGGRAPH_CHECKPOINT_BACKEND=postgres
export AGENT_EXECUTION_MODE=queued AGENT_RUN_DISPATCH=celery
# optional synthetic HITL write path:
# export HITL_ENABLED=true HITL_STAGING_TOOLS_ENABLED=true
# optional real RAG:
# export EMBEDDING_PROVIDER=remote RERANKER_PROVIDER=remote EMBEDDING_API_KEY=... RERANKER_API_KEY=...

make tls-local-cert      # local self-signed only; never production TLS
make monitoring-token    # fail-closed Prometheus bearer token

docker compose -f deploy/compose/docker-compose.yml config -q   # parses (verified: 14 services)
docker compose -f deploy/compose/docker-compose.yml up -d --build
docker compose -f deploy/compose/docker-compose.yml ps
docker compose -f deploy/compose/docker-compose.yml exec -T app \
  curl -fsS http://localhost:8000/api/health
curl -k "https://localhost:${NGINX_HTTPS_PORT:-443}/api/health"   # API is exposed via Nginx only
docker compose -f deploy/compose/docker-compose.yml down          # add -v only to delete data
```

Notes: Nginx `443`/`80`, Grafana `3000`, Alertmanager `9093` are host-published
(overridable). Postgres/Redis/Qdrant/Prometheus are **container-internal, no host
port**. `docker compose config -q` with dummy secrets exits 0 (only the obsolete
`version` warning).

### 3b. Native PG/Redis fallback (documented path — NOT verified now)

Works without Docker only if a host PostgreSQL and Redis are running. At this
snapshot host `:5432` and `:6379` are **closed**, so this path is **blocked**.

```bash
# Prereq (NOT run by this audit): start host PostgreSQL + Redis first.
export DATABASE_URL="postgresql://postgres:postgres@localhost:5432/csai"
export REDIS_URL="redis://localhost:6379"
export SESSION_STORAGE_BACKEND=redis
export LANGGRAPH_CHECKPOINT_BACKEND=postgres
export AGENT_EXECUTION_MODE=queued AGENT_RUN_DISPATCH=celery
alembic upgrade head
make dev    # uvicorn :8000 (single API process)
# in separate shells:
celery -A runtime.celery_app:celery_app worker -Q agent_runs -c 2
celery -A runtime.celery_app:celery_app beat --schedule=/tmp/celerybeat-schedule
# verification:
make runtime-verify
TEST_DISTRIBUTED_DB_URL="$DATABASE_URL" TEST_REDIS_URL="$REDIS_URL" make runtime-e2e
```

No Nginx/TLS/Grafana in this path; it is a functional, single-process-API lane.

## 4. Fail-closed invariants that must NOT be relaxed

- **No real ERP writes.** ERP tools are query-only (`tools/erp_tools.py`); the
  only write-ish tools are synthetic in-process staging tools. Do not present
  them as real refund/order-change.
- **Production/industrial profile requires HITL on.** `CSAI_RUNTIME_PROFILE=industrial`
  rejects `HITL_ENABLED=false`; approval is mandatory for HIGH-risk writes.
  *Precision note:* in the **non-industrial** base profile, `HITL_ENABLED=false`
  means HIGH-risk tools are **not** refused — they execute (documented fail-open
  boundary, see `docs/design/human-in-the-loop.md`). Therefore never disable HITL
  in production/industrial and never treat the base default as a safety proof.
- **Writes outside a durable run are always refused.** Declared side-effect tools
  invoked on the `/api/chat` fast path (no run context, no idempotency ledger)
  are rejected by `is_ungoverned_side_effect` (`core/hitl/gate.py`), independent
  of HITL.
- **No response cache on the production graph path.** `graph_response_cache_allowed`
  returns `False` unless `DEV_MODE`; also false for durable runs, multimodal,
  approvals, tool executions, degraded responses, ERP read errors, and human
  handoff requests. Semantic/fuzzy fallback stays off by default.
- **Memory session/checkpoint is dev/test only.** Production validation rejects
  `SESSION_STORAGE_BACKEND!=redis`, `LANGGRAPH_CHECKPOINT_BACKEND=memory`, and
  `AGENT_RUN_DISPATCH=inline`.
- **MCP fail-closed.** `MCP_ENABLED=true` with an empty allowlist is a startup
  error; unclassified servers are treated HIGH and not registered.

## 5. Verified vs not verified, with evidence

**Verified now**
- Docker daemon reachable; container-internal PG/Redis/Qdrant; no host publish
  (`docker ps`, `docker port`, `ss -ltnp`).
- This repo's compose parses and enumerates 14 services (`docker compose config`).
- Live stack infra health: postgres checkpoint, redis, qdrant, database healthy;
  LLM degraded (`curl -k https://127.0.0.1:18444/api/health`).
- Live PID1 wiring: `HITL_ENABLED=true`, `MCP_ENABLED=true` with allowlist,
  `A2A_AFTERSALES_INTERNAL_HTTP=true` + peer endpoint, `SESSION_STORAGE_BACKEND=redis`,
  `LANGGRAPH_CHECKPOINT_BACKEND=postgres`, `AGENT_RUN_DISPATCH=celery`.
- A2A peer, worker, beat containers Up (healthy); monitoring containers Up.
- Config defaults via source read: `core/config.py`, `cache/cache_policy.py`,
  `core/checkpointer.py`, `core/hitl/gate.py`, `tools/tool_registry.py`.

**Not verified now**
- This repo's own `docker compose up` end-to-end (only the sibling `phase1test`
  stack is running; I did not start/kill anything).
- Real-model (MiniMax) app path and any provider call; live LLM is degraded.
- Real RAG (remote embedding/reranker + corpus), MCP live business call, HITL
  `interrupt→approve→resume`, metrics scrape/alert firing, OTel trace export,
  and performance/token numbers.
- Native PG/Redis fallback (host ports closed; nothing installed).
- Background eval result (`17-final-frozen-20261203` still running; untouched).

**Evidence paths**
- Compose: `deploy/compose/docker-compose.yml`, `deploy/compose/*.yml`
- Make: `Makefile`
- Config: `core/config.py` (HITL 991, MCP 746, session 359, checkpoint 792–864, dispatch 892–946)
- Cache guard: `cache/cache_policy.py:274`
- Checkpoint: `core/checkpointer.py`; session: `core/session/session_manager.py:477`
- HITL: `core/hitl/gate.py`, `core/hitl/risk.py`, `tools/hitl_staging_tools.py`, `tools/tool_registry.py`
- MCP: `scripts/prepare_standard_protocol_config.py`, `tools/readonly_mcp_product_documents.py`
- A2A: `integrations/a2a_policy/business_server`, compose `a2a-peer`
- Health/metrics routes: `api/routes/monitoring.py`
- Running eval: `artifacts/eval/final-20261203/17-final-frozen-20261203/` (read-only)

## 6. Explicit unknowns

- Whether the sibling `phase1test` source equals this worktree byte-for-byte
  (project labels only show the compose path).
- Whether Prometheus is actually scraping and alert rules are firing.
- Whether the MCP allowlist SHA-256 matches the currently mounted catalog at call time.
- Real provider cost/latency/token figures and any enterprise/production acceptance.
