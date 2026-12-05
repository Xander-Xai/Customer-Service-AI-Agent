# Final local test summary — 2026-12-05

| Check | Result | Evidence |
|---|---|---|
| Unit suite | **4268 passed, 5 skipped, 0 failed** (433.36s) | `unit-tests-final.log` (raw log in audit archive) |
| Security tests | **31 passed** | `security-tests.log` |
| Targeted runtime/HITL | **53 passed** | `runtime/summary.json` |
| Gate11 worker-kill | **40/40 passed**, 0 mismatch, 0 duplicate | `runtime/summary.json` |
| Oracle negative controls | **11/11 defects**; 50 replayed, 48 unchanged + 2 expected fault-injection changes, 0 unexpected mismatch | `eval/oracle-negative.json` |
| Real-Redis cache | cross-fact false hit reproduced | `performance/cache-behavior.json` |
| Local deterministic concurrency | 1/5/10/20 tiers, success 1.0 | `performance/concurrency*.json` |
| Docs audit | **OK, 106 docs** | `audit-docs.log` |
| Public boundary | **OK** | `public-boundary.log` |
| Ruff check/format | **PASS** | `ruff.log`, `ruff-format.log` |
| OpenAPI snapshot | **OK (73 paths)** | prior command log |

Note: the unit suite was re-run with a local Redis available; the earlier 4 failures were
3 doc-consistency issues fixed in this branch and 1 Redis-unavailable test environment
flake. The final run is clean.
