# 2026-12-05 Diagnostic Results

Status: **NOT FORMAL HUMAN-CONFIRMED ACCURACY**

## Dataset

- `tests/eval/agent_cases_v2.jsonl`: 301 cases, `unknown_provenance`,
  SHA-256 `2a0fc08b1e8fa56bc778855f2de6c02310f056e993e2f10bf0b7beaecb0d0eb0`.
- Formal human-confirmed denominator: **0**; formal metrics `NOT_MEASURED`.
- Security candidates: 40, 0/40 human-reviewed.

## Real MiniMax (synthetic fixture ERP)

| Batch | Cases | Oracle pass | Business completed | Route acceptable | Tool success |
|---|---:|---:|---:|---:|---:|
| frozen part 1 | 85 | 83 | — | — | — |
| frozen part 2 | 95 | 88 | — | — | — |
| frozen combined | 180 | 171 | 145 | 179 | 260/260 |
| dev | 61 | 54 | 50 | 55 | 79/79 |
| validation | 60 | 53 | 48 | 60 | 77/77 |
| **descriptive total** | **301** | **278** | **243** | **294** | **416/416** |

Other facts: 0 unauthorized side effects, 0 duplicate side effects, 0 forbidden tool
runs; 15 fault-injection cases fired a fault; 614,718 input / 103,618 output tokens;
p50 8.34s, p95 22.92s.

The split runs are not one pre-registered batch: frozen was completed as 85+95 because
the first run hit the 30-minute budget. The 301 totals are descriptive, not a formal
accuracy score.

## Known failure classes

- 7 `tool_staging_readonly_*`: dataset path conflict (pending human adjudication).
- 6 `rag_no_evidence_refusal_*`: model did not use explicit refusal wording.
- 6 route-label cases (stale knowledge, unreadable multimodal, empty-result).
- 1 changed-intent follow-through, 1 cancellation confirmation.
- 1 unnecessary A2A approval.
- 1 empty-result fault case where the fault never fired (invalid fault-path measurement).

## Other evidence

- Gate11: 40/40, 0 checkpoint mismatch, 0 duplicate side effect.
- Targeted runtime/HITL tests: 53 passed.
- Oracle self-test: 11/11 injected defects; 50 controls replayed, 48 unchanged, 2 expected fault-injection changes (`exception_erp_timeout_001/004`), 0 unexpected mismatch.
- Smoke-5: 4/5 first run; timeout case re-probed 3/3.
- Cache: fuzzy cross-fact false hit reproduced; default off.
