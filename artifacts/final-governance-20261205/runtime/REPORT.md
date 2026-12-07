# Runtime Governance Evidence — 2026-12-05

Worktree: `/home/dev/projects/customer-service-final-governance-20261205`
Branch: `feat/interview-evidence-final-governance-20261205`
HEAD: `eb8daf261d52df907ef94d57e97e7b756ad94dff` (dirty tree — see caveat)

## Environment

| Component | Value |
|---|---|
| Python | 3.10.12 (`/home/dev/projects/customer-service-ai-agent/.venv/bin/python`) |
| pytest | 9.0.3 (pytest-asyncio 1.4.0, pytest-timeout 2.3.1) |
| PostgreSQL | 15.20 — `csai-final-pg` @ `127.0.0.1:55433` |
| Redis | 7.4.12 — `csai-final-redis` @ `127.0.0.1:56379` |
| Celery | 5.6.3 |
| LangGraph | 1.2.2 (langgraph-checkpoint-postgres 3.1.2) |

No real LLM/provider calls. Other Docker containers untouched.

## 1. Ported Redis admission test

`tests/integration/runtime/test_llm_admission_redis.py` ported from branch
`feat/memory-resource-governance-20261127` (HEAD `ee649dc7`). It is byte-for-byte
identical to the source and compatible with the current `llm/admission.py`
(`admit_provider_attempt`, `client_override`, oversize `retry_after=None`). The
`TEST_REDIS_URL` skip gate is preserved.

| Item | Result |
|---|---|
| Exit code | 0 |
| Passed / failed / skipped | 2 / 0 / 0 |
| Shared atomic RPM/TPM across 2 clients | 3 admitted, 9 rejected of 12 |
| Oversize request | rejected (`retry_after=None`), next 9-token request succeeds (no partial debit) |

## 2. Targeted real-infra suite (7 files)

Command (see `targeted-suite.log`):

```
TEST_DISTRIBUTED_DB_URL=postgresql://postgres:postgres@127.0.0.1:55433/csai_runtime_test \
TEST_REDIS_URL=redis://127.0.0.1:56379 \
python -m pytest -q --no-cov -o addopts='' -p no:cacheprovider -rA <7 files>
```

**Result: 53 passed, 0 failed, 0 skipped, 0 errors — exit code 0** (134.46s).

| File | Passed |
|---|---|
| test_llm_admission_redis.py | 2 |
| test_hitl_approval_flow.py | 14 |
| test_hitl_langgraph_interrupt.py | 8 |
| test_hitl_resume_fault_injection.py | 6 |
| test_side_effect_claim_lease_pg.py | 10 |
| test_stale_worker_fencing_pg.py | 10 |
| test_cross_process_checkpoint.py | 3 |

## 3. Gate11 repeat (worker kill → checkpoint recovery → side effect once)

Target: `test_tool_idempotency.py::test_gate11_side_effect_tool_executes_exactly_once_across_worker_kill`

| Campaign | Runs | Pass | Fail | Exit | Wall |
|---|---|---|---|---|---|
| Calibration | 5 | 5 | 0 | 0 | 107.5s |
| Full | 40 | 40 | 0 | 0 | 662.9s |

Per-iteration duration: min 15.92s / p50 16.34s / p95 16.85s / max 17.14s.

Fault accounting (each pass asserts all of these internally):

| Metric | Value |
|---|---|
| Planned / actual faults (SIGKILL worker-A) | 40 / 40 |
| Valid recoveries (reconciler + checkpoint resume, attempt≥2) | 40 |
| Startup failures (worker-A never executed side effect) | 0 |
| Checkpoint episode mismatch (`CheckpointEpisodeMismatch`) | 0 |
| Duplicate side effects (counter > 1 / duplicate ledger row) | 0 |
| Timed-out iterations | 0 |
| Iterations with diagnostics artifacts | 0 |
| Dropped failures | 0 |

Post-campaign leak check: no `idem:*` keys, no broker `unacked`/`unacked_index`,
no leftover `celery_worker_runner` processes.

## Flake classification

No flakes observed in this window (0/40 failures, zero diagnostics artifacts).

## Caveat / blockers

- Tree was dirty at run time from **pre-existing, unrelated** evaluation changes;
  the only runtime change was the new untracked admission test. Results attest to
  this working tree, not a single clean commit (`clean_tree_throughout=false`).
- No blockers.

## Artifacts

- `summary.json` — machine-readable summary
- `targeted-suite.log`
- `gate11-run5.log`, `gate11-repeat/repeat-20261205T092916Z/`
- `gate11-run40.log`, `gate11-repeat-40/repeat-20261205T093113Z/`
