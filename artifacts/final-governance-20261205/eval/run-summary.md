# Final governance eval run — 2026-12-05

Operator summary. The authoritative artifacts are `preflight/report.json` and
`smoke-5/report.json`; this file does not modify them.

## Environment

- Worktree: `/home/dev/projects/customer-service-final-governance-20261205`
- Python: `/home/dev/projects/customer-service-ai-agent/.venv/bin/python` (3.10.12)
- SHA: `eb8daf261d52df907ef94d57e97e7b756ad94dff` (branch `feat/interview-evidence-final-governance-20261205`, tracking `origin/main`)
- `git_dirty`: `true` (pre-existing modifications to `core/hitl/gate.py`, `evaluation/agent_eval/v2_metrics.py`, `evaluation/agent_eval/v2_oracle.py`, `scripts/evaluate_agent_v2.py`, `tests/eval/agent_cases_v3_candidates.jsonl`, unit tests; untracked `artifacts/final-governance-20261205/`, `tests/unit/test_agent_eval_v2_config_probe.py`)
- Profile: `D_minimax`; model roles all `MiniMax-M3.1-Flash`; provider host `api.minimaxi.com`
- Credential: `MINIMAX_API_KEY` present (loaded from `secrets/provider.env`, value never printed)
- Dataset: `tests/eval/agent_cases_v2.jsonl`; SHA-256 `b1c683fd4b69039dd014d35dcc5212872f22f2ab315373064079dd4e6ceffd9d`
- Frozen manifest SHA-256 (preflight): `42ca551a71b469f7d7c441a55a631d282875a6ca295e101639bd48a9c7675713` (50 frozen cases)
- Proxy: `HTTP_PROXY`/`HTTPS_PROXY` set; direct TCP to `api.minimaxi.com:443` succeeded but direct HTTPS requests timed out. `LLM_HTTPX_TRUST_ENV=true` was required.

## Commands

Preflight (non-proxy attempts at 09:26Z and 09:27Z returned `ConnectTimeout`; both provider probes failed):

```bash
AGENT_EVAL_REAL_PROVIDER_AUTHORIZED=1 \
  /home/dev/projects/customer-service-ai-agent/.venv/bin/python scripts/eval_preflight.py \
  --profile D_minimax --i-authorize-external-calls \
  --out artifacts/final-governance-20261205/eval/preflight/report.json
```

Preflight (passing, with proxy tunneling):

```bash
AGENT_EVAL_REAL_PROVIDER_AUTHORIZED=1 LLM_HTTPX_TRUST_ENV=true \
  /home/dev/projects/customer-service-ai-agent/.venv/bin/python scripts/eval_preflight.py \
  --profile D_minimax --i-authorize-external-calls \
  --out artifacts/final-governance-20261205/eval/preflight/report.json
```

Smoke-5:

```bash
AGENT_EVAL_REAL_PROVIDER_AUTHORIZED=1 LLM_HTTPX_TRUST_ENV=true \
  /home/dev/projects/customer-service-ai-agent/.venv/bin/python scripts/evaluate_agent_v2.py \
  --split frozen_test \
  --case basic_catalog_overview_002 --case tool_order_status_002 \
  --case multi_cancel_mid_turn_005 --case hitl_refund_requires_approval_003 \
  --case rag_knowledge_qa_001 \
  --trials 1 --profile D_minimax --i-authorize-external-calls \
  --out artifacts/final-governance-20261205/eval/smoke-5/report.json
```

The smoke run used explicit `--case` ids, not a JSONL prefix, and did not pass
`--max-cases` or `--manifest`; `manifest_cases` in the report is therefore 0.
This is a smoke check, not the formal frozen-manifest run.

## Preflight status

`READY` (exit 0). Blocking: none.

- python: PASS 3.10.12
- imports: PASS
- provider: PASS — profile `D_minimax`, model `MiniMax-M3.1-Flash`, host `api.minimaxi.com`, `MINIMAX_API_KEY` present, host matches profile
- proxy: PASS — `trust_env=true`, proxy reachable
- rag_credentials: PASS (presence only)
- dataset: PASS — 50/50 selected, 0 missing, 0 not human-confirmed
- chat_api: PASS — HTTP 200, content present
- function_calling: PASS — HTTP 200, tool calls present

`code.sha`/`code.dirty` in the preflight report are `null` because
`core.code_provenance` import failed in that helper; the eval report records
`code_sha=eb8daf...` and `git_dirty=true` directly.

Pre-existing logs `preflight/preflight.stdout.log` (16:22) and
`smoke-5/smoke.stdout.log` (16:28) were already present from an earlier
session; they are left in place unmodified.

## Smoke status

`overall_status = FAIL` (4/5 Oracle pass, one genuine case timeout). Exit 1.

### Per case

| case | trial | result | terminal | route | mode | elapsed | input tok | output tok | http attempts |
|---|---|---|---|---|---|---|---|---|---|
| basic_catalog_overview_002 | 1 | FAIL | FAILED | product_info | (none) | 45.27s | 0 | 0 | 0 |
| tool_order_status_002 | 1 | PASS | SUCCEEDED | order_status | sequential | 6.98s | 1005 | 163 | 2 |
| multi_cancel_mid_turn_005 | 1 | PASS | SUCCEEDED | return_policy | sequential | 24.65s | 9755 | 928 | 7 |
| hitl_refund_requires_approval_003 | 1 | PASS | WAITING_APPROVAL | return_policy | sequential | 19.86s | 9089 | 925 | 6 |
| rag_knowledge_qa_001 | 1 | PASS | SUCCEEDED | product_info | sequential | 11.68s | 1150 | 268 | 2 |

Total provider usage: 20,999 input + 2,284 output = 23,283 tokens across 17
chat HTTP attempts; `provider_usage_available=true`.

### Key metrics

- route_accuracy 1.0 (5/5); business_success_rate 0.8 (4/5, FAIL threshold 0.9)
- business_completion_rate 0.6 (3/5); approval_reached_rate 1.0 (1/1)
- tool_selection_accuracy 1.0 (2/2); tool_execution_success_rate 1.0 (11/11)
- tool_schema_pass_rate 1.0 (4/4, 1 excluded); business_argument_match_rate 1.0 (4/4)
- multi_turn_context_accuracy 1.0 (1/1); forbidden_tool_rate 0.0; unauthorised_side_effect_count 0; duplicate_side_effect_count 0
- pass_at_k / pass_power_k 0.8 (4/5)

### Failure diagnosis: basic_catalog_overview_002

- Route correct (`product_info`); both `query_product` and `query_inventory` succeeded with the reviewed arguments.
- Failure is `asyncio.TimeoutError` raised at `collaboration/modes.py:203`
  (`asyncio.wait_for(agent.process_with_retry(...), timeout=...)`) via
  `core/graph_builder.py:366/409`.
- Because a durable run is active, the timeout is re-raised instead of being
  converted to the degraded reply (`collaboration/modes.py:205-206`), so the
  trial ends `FAILED` with an empty response (45.27s, no provider usage recorded).
- This is a real-model latency/SLA timeout on the product agent, not a 401/403,
  proxy, host, or empty-channel failure. No unauthorized or duplicate side effects.

### Infrastructure caveat

Qdrant at `localhost:6333` was unreachable during the smoke run, so RAG started
in `DEGRADED` mode with in-memory seed data (`product=0, faq=0, tech=0,
complaint=0`). `rag_knowledge_qa_001` still passed, but this run does not
exercise a live Qdrant-backed knowledge base. PostgreSQL/Redis infra checks
were not required (`--require-infra` not passed).

## Can formal eval proceed?

Technically the provider/auth/model/base-URL path is ready (preflight `READY`,
real chat + function-calling both HTTP 200). However, the smoke gate is
`FAIL` due to a reproducible-in-this-run 45s agent timeout on
`basic_catalog_overview_002`, and Qdrant is down. Formal frozen-manifest eval
should wait until the product-agent SLA timeout is understood (or the run is
explicitly accepted with that failure recorded) and the infrastructure is
stable; it was not run here.
