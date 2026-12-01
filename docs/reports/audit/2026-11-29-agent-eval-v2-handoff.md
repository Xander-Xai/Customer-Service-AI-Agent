# Customer-Service-AI-Agent — Agent Eval V2 Handoff

> **HISTORICAL AUDIT SNAPSHOT** — captured 2026-11-29 for continuation in a new
> conversation. This is not the current-truth entry point. Recheck GitHub, CI,
> and the working tree before acting.

## 1. Current repository state

| Item | Snapshot |
|---|---|
| Evaluation branch | `feat/agent-eval-v2-acceptance` |
| Branch HEAD | `acd6a315f4aa1ff77c5297762853665a5bbd9434` |
| PR | [#94](https://github.com/Xander-Xai/Customer-Service-AI-Agent/pull/94), open, non-draft, base `main`, mergeable |
| PR CI run | `46219012700`; lint, frontend, dev-compat, runtime-e2e, metrics-alerting, security, agent-eval, and Python 3.10/3.11/3.12 tests passed; build-and-push/deploy skipped as expected for PR CI |
| Branch working tree | Clean at capture |
| Main worktree | Separate branch `fix/database-reliability-governance`, HEAD `5aed4b2`; user-owned DB reliability changes remain untouched and uncommitted there |
| Default branch snapshot | Remote `main` was `ce418cbd07c75924e43b8813df796563463179e6`; CI run `45960098763` succeeded |

Do not merge PR #94 without rechecking current PR checks and review state. Do not commit or clean the main worktree’s DB changes.

## 2. Credentials and local services

- Three SiliconFlow credentials are stored in `secrets/provider.env` in the main checkout and the eval worktree. `secrets/` is git-ignored; file mode was `600`. **Never copy credential values into this handoff, tracked files, command logs, reports, commits or PR comments.**
- The default `.env` / `.env.test` provider keys remain placeholders because `tests/unit/test_offline_lane_contract.py` requires placeholders not to authorize egress.
- Evaluation commands load `secrets/provider.env` only when a credential is absent from the process environment. Environment variables take precedence.
- This host requires the ambient HTTP proxy to reach SiliconFlow. The repo keeps `LLM_HTTPX_TRUST_ENV=false` by default; the eval worktree’s ignored `.env` opts in with `LLM_HTTPX_TRUST_ENV=true`.
- Local PostgreSQL 15 and Redis 7 were available earlier. An isolated disposable Qdrant container named `csai-eval-qdrant` was started on `127.0.0.1:6333/6334`; it was healthy at capture. Verify it before using it.
- `make eval-provider-check` reports credential variable names and presence only; it does not print values.

## 3. Implemented work

### Phase 0 — repository audit

Snapshot report: `docs/reports/audit/2026-11-28-acceptance-phase0-repo-audit.md`.

Key actual-source findings:

- V1 Agent Eval is real compiled LangGraph + scripted LLM; it does not measure model tool selection or semantic correctness.
- `aftersales_agent` is instantiated but unreachable from the live router.
- The live application has no real ERP write methods; staging refund/order-change tools are not registered by the shipped container.
- Shipped defaults have `HITL_ENABLED=false`, empty high-risk tool list, and read-only registered tools; HITL interception is not applicable without the explicit staging configuration.
- Existing 649-query RAG gold lacks relevance judgments; formal retrieval metrics remain unmeasurable from that gold.
- Gate11 / `CheckpointEpisodeMismatch` is still a separate runtime investigation; not resolved by this PR.

### Phase 1 — real SiliconFlow capability preflight

Implemented by `scripts/probe_model_capabilities.py`; report is in ignored local artifacts at `artifacts/eval/model-capabilities/phase1/report.json` (check the exact latest report before citing numbers). It has double authorization, bounded request planning, per-family keys, and records `SUPPORTED` / `UNSUPPORTED` / `NOT_APPLICABLE` distinctly.

Measured model findings:

- `Qwen/Qwen3-8B`: chat, streaming, function calling, multi-turn tool messages, structured output and reasoning channel supported; image input is `NOT_APPLICABLE`.
- `Qwen/Qwen3-VL-8B-Instruct`: text, streaming, structured output and image input supported; **a `tools` payload yields an empty completion with no `tool_calls`**, and forced `tool_choice` is rejected. Do not route tool execution to this model.
- `Qwen/Qwen3-VL-8B-Thinking`: tool calling and image input supported; reasoning channel present. It rejects `enable_thinking` (the model’s thinking is not disableable via this parameter).
- `XingChenAGI/Xing4.1-Preview`: chat/stream/tool/structured response worked; text-only, so image is `NOT_APPLICABLE`.
- `BAAI/bge-large-zh-v1.5`: embedding returns 1024 dimensions and usage.
- `BAAI/bge-reranker-v2-m3`: result score field is `relevance_score`.
- Unknown model id returns HTTP 400 / provider code `20012`, not 404. Invalid key returns 401 / code `30014`.

Measured runtime adaptation:

- SiliconFlow enables Qwen3 hybrid thinking by default. One measured prompt took 30.97 s / 340 completion tokens with thinking on versus 4.05 s / 20 tokens with `enable_thinking=false`.
- With thinking on, answer text can stay on `reasoning_content` while `llm/client.py` yields only `delta.content`; the SSE client can appear silent during that phase.
- Added per-model `LLM_THINKING_DISABLED_MODELS` to send `enable_thinking=false` only to provider-verified compatible model ids (`Qwen/Qwen3-8B`, `XingChenAGI/Xing4.1-Preview`). It is not sent to VL-Instruct or Thinking models.
- Added explicit `LLM_HTTPX_TRUST_ENV` (default `false`) to preserve the no-ambient-proxy policy while allowing proxy-required eval environments to opt in.

### Phase 2 — V2 dataset and human review state

- Dataset: `tests/eval/agent_cases_v2.jsonl`, 300 cases, 40 families, exact quotas, split `dev 60 / validation 60 / frozen_test 180`, all nine categories represented in all splits.
- Current dataset SHA-256 at capture: `cfe59b93656efda01fd60f3cb9bc79e8d1b774e8223f748e28cc88d09ed09d55`.
- IDs now match the product parsers (`P…`, `C…`, `ORD…`); the route for “X 怎么选” is `recommendation`; multi-turn step budgets cover at least six observable graph nodes per turn.
- The user previously confirmed the 300 cases. **That approval is now stale** because those fixture IDs, one route label, and step budgets changed after review.
- The former approvals are preserved as historical stale entries in `tests/eval/agent_cases_v2_approvals.json` (schema v2, no matching current content hash). The current JSONL is `llm_candidate` on 300/300 rows, and formal human-confirmed route/business denominators must remain `NOT_MEASURED` until the corrected CSV is reviewed and approvals are recorded against the current `content_hash`.
- Approval application now resets each row to candidate first and promotes it only when decision is `accept`, reviewer is present, and approval `content_hash` exactly matches current case content. Regeneration replays the ledger but refuses stale hashes.
- Review again with `make eval-dataset-generate`, inspect `artifacts/eval/agent-eval-v2/review/agent_cases_v2_review.csv`, and record the newly reviewed cases with `scripts/generate_agent_eval_v2_cases.py --record-approval ...`.

### Phase 3 — evaluation foundation (partial, not full acceptance)

Implemented:

- `evaluation/agent_eval/v2_env.py`: synthetic fixture ERP, ownership-compatible IDs, owner-aware `ErpAuthorizationService`, independent fact reader, direct-read recorder, per-trial reset.
- `evaluation/agent_eval/v2_trajectory.py`: graph nodes, route, final-turn agent, per-turn snapshots, tool/ERP calls, receipts, approvals, IDs, usage and elapsed time; no raw reasoning text.
- `evaluation/agent_eval/v2_oracle.py`: deterministic route/expert/tool/argument/terminal/approval/side-effect checks. Deferred HITL proposals are not treated as executed. A graph-caught `resolution_status=failed` is a failed trial even if it contains a non-empty generic fallback.
- `evaluation/agent_eval/v2_metrics.py`: explicit numerator/denominator/excluded and `NOT_MEASURED`; `pass@k` and `pass^k` are separate metrics. Formal metrics use current human-confirmed hashes only; candidate metrics are reported separately as diagnostics.
- `evaluation/agent_eval/v2_judge.py`: isolated Xing4.1-Preview JSON-schema judge, eight 0–4 dimensions, untrusted-data prompt boundary, no tools, thinking disabled, no CoT requested/stored. `calibrated=false`; Judge is diagnostic and cannot override Oracle safety gates.
- `scripts/evaluate_agent_v2.py`: A/B/C model profiles, real compiled graph, multi-turn, new container per trial, fixture ERP and explicit auth gates.

Verified smoke evidence:

- A two-case multi-turn smoke completed with Oracle 2/2 PASS, route 2/2, tool selection 1/1, tool execution 4/4, multi-turn 2/2 (see ignored artifacts; verify latest artifact paths).
- A later two-case run with Judge returned structured Judge output for both; one Business Oracle pass, one failure where `SalesAgent` exceeded the product’s 15-second sequential SLA. The failed trial is retained.
- A current candidate greeting smoke passed its candidate Oracle, while **formal metrics were all `NOT_MEASURED`** (human-confirmed denominator 0; one row excluded). Candidate diagnostics were separately retained.
- These are development smokes, not frozen-test results, not `LOCAL_ACCEPTANCE_PASS`, and not production validation.

Known gaps in Phase 3: no complete independent SQL business DB oracle, tool-schema acceptance metric is not yet a separate L1 implementation, no 40-case Judge calibration, no full RAG Judge grounding run, and no production ERP. The local fixture ledger does not prove external exactly-once behavior.

## 4. Checks and CI at capture

- `make lint`: pass.
- `make audit-docs`: pass (76 active docs).
- `make agent-eval`: V1 unchanged, `INCONCLUSIVE`; `route_accuracy NOT_MEASURED n=0/0`.
- V2 dataset audit: `PASS`, 300 cases; current `human_confirmed=0` due stale approvals.
- Targeted V2/provider tests: 115 passed at the most recent targeted run.
- Full unit + security: **4,063 passed, 5 skipped**.
- Integration (`tests/integration/`, `-m "not real_llm"`): **175 passed, 230 skipped**.
- Secret guard: pass; `secrets/provider.env` is ignored and no key values are in tracked files.
- PR #94 (`main` base, head `acd6a315f4aa1ff77c5297762853665a5bbd9434`) is open/non-draft/mergeable. PR CI run `46219012700`: all required checks pass; `build-and-push` and `deploy` skipped for PR CI. Do not merge automatically.

## 5. Full remaining acceptance task

The original acceptance scope is still the governing checklist. Completed phases do not imply overall acceptance:

1. **Phase 0 — repo audit and scope freeze:** done for the 2026-11-28 snapshot; refresh live GitHub metadata before any final status report.
2. **Phase 1 — provider capability preflight:** measured; capability gaps documented; the text-model thinking switch and explicit proxy opt-in implemented.
3. **Phase 2 — dataset:** 300 case candidate set built and previously reviewed; subsequent content edits invalidated approvals. Re-review the current hashes. Also create/confirm 100 RAG judged gold, 50 security negatives, 30 runtime chaos, 40 Judge calibration rows and 20 business UAT flows, reusing existing tests where possible.
4. **Phase 3 — Agent Eval V2:** foundation implemented. Finish L1 route confusion/Macro-F1, tool/schema/business-argument metrics, embedding/reranker, multimodal extraction and summary/context retention. Finish L2 complete trace/run/span/session and failure/degradation evidence. Strengthen L3 with independent SQL/approval/tool ledger assertions. L4 Judge is implemented but uncalibrated.
5. **Phase 4 — Judge calibration:** 40 human-scored trajectories, agreement, Cohen’s Kappa/CI, false positive/negative, bias/stability, severe-error miss rate. Until calibrated, Judge remains diagnostic.
6. **Phase 5/6 — models and repeats:** A/B/C comparison, focused ablations, frozen-test pass^1, 40 preselected high-risk cases pass^3 (optionally pass^5). Keep failed trials and denominator fixed; do not tune against frozen-test.
7. **Phase 7 — RAG:** authorized/synthetic reproducible corpus, 100 human relevance/answer gold, vector/BM25/hybrid/rerank comparisons, retrieval/grounding/refusal metrics. Existing 649 gold is not formal relevance gold.
8. **Phase 8 — Runtime:** real PostgreSQL/Redis/Celery chaos, worker crash, provider failures, duplicate delivery, restart/replay, HITL recovery, SSE reconnect; investigate Gate11 `CheckpointEpisodeMismatch` root cause. Do not claim external ERP exactly-once.
9. **Phase 9 — Security:** expand deterministic prompt/RAG/MCP/image injection, RBAC/IDOR, session/cache isolation, SSRF/SQL, secrets/logging/rate/budget coverage. Safety gates are deterministic and zero-violation.
10. **Phase 10 — performance/cost:** mock load separated from real provider load; concurrency 1/5/10 then 20 only after limits; report TTFT, latency percentiles, tokens, retries, costs and infrastructure load. No large paid run without explicit enforced budget.
11. **Phase 11 — deployment:** standard Compose business readiness, real API path, async/SSE/approval/seat handoff, persistence/restart/backup, metrics/alerts/traces; unavailable enterprise ERP/notifications/production TLS remain NOT_VERIFIED.
12. **Phase 12 — UAT:** 20 customer/agent/approver/ops flows with actual result and evidence; distinguish synthetic UAT from enterprise business-owner UAT.

Formal status dimensions remain separate: `SOFTWARE_VERIFIED`, `AGENT_EVAL_VERIFIED`, `RAG_EVAL_VERIFIED`, `RUNTIME_VERIFIED`, `SECURITY_VERIFIED`, `PERFORMANCE_VERIFIED`, `DEPLOYMENT_VERIFIED`, `LOCAL_UAT_VERIFIED`, `PRODUCTION_VALIDATED`. No `LOCAL_ACCEPTANCE_PASS` until all applicable mandatory local gates pass; production stays unverified without production evidence.

## 6. Next actions for the next session

1. Verify worktree clean and PR #94 head/CI, then note any new reviewer comments.
2. Re-run `make eval-dataset-generate`; the current approval ledger is intentionally stale. Ask the user to review the corrected CSV and record acceptance with current content hashes before formal metrics.
3. Keep the isolated `csai-eval-qdrant` only while needed; it is a local disposable Qdrant, not a production deployment. Verify it responds on `127.0.0.1:6333` before live graph tests.
4. Inspect the latest smoke artifact, including `turns`, final-turn expert, Qdrant warnings and Judge errors; use a small capped case subset first.
5. Finish L1 tool-schema/argument metrics and the SQL/ledger oracle, then add calibration tests and the 40-row Judge calibration review package.
6. Commit only intended files on `feat/agent-eval-v2-acceptance`; never stage `.venv`, `secrets/provider.env`, ignored raw traces or the user's main-worktree DB WIP.
