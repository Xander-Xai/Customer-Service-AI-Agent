# 2026-12-05 证据定向治理（B+）

Status: **REVIEW_REQUIRED / local recheck complete; formal metrics NOT_MEASURED**
Branch: `feat/interview-evidence-final-governance-20261205`

This directory contains the evidence-oriented governance record. It does not
claim production acceptance or human-confirmed model quality.

## Scope

- Evaluator correctness: `PASS` vs `MEASURED`, failed-gate aggregation,
  approval/side-effect scoping, config probe timing, full frozen split,
  cache fallback wiring.
- Dataset provenance: 301 formal cases are `unknown_provenance`; formal
  human-confirmed metrics stay `NOT_MEASURED`.
- Reviewer package: 7 route disputes, 7 staging-path disputes, security-40.
- Runtime evidence: 53 targeted real-PostgreSQL/Redis tests + Gate11 40/40.
- Real MiniMax: preflight, smoke-5, a targeted timeout probe, and a two-part
  301-case diagnostic across four batches (frozen 85+95, dev 61, validation 60):
  Oracle 278/301, business_completed 243/301, route 294/301, tool success
  416/416, 0 unauthorized/duplicate side effects. **Diagnostic only**, not a
  single pre-registered batch and not formal human-confirmed accuracy.

## Key files

| File | Purpose |
|---|---|
| `DATASET-PROVENANCE-AND-REVIEW.md` | PR #103/#104 provenance reconciliation and counts |
| `route-label-dispute-review.jsonl` | 7 route-label adjudication rows |
| `staging-path-dispute-review.jsonl` | 7 staging path/tool conflicts |
| `security-40-review-status.md` | 40 security candidates, 0/40 human review, real 2026-12-06 diagnostic |
| `RECHECK-20261206.md` | clean-SHA runtime rerun, Gate11 timing, 301 Oracle replay |
| `SOAK-20261206.md` | real PG/Redis/Celery 1/2/4-worker soak and failures |
| `PERFORMANCE-20261206.md` | real MiniMax provider TTFT and 20x3 stability |
| `ABLATION-20261206.md` | Multi-Agent comparability probe, Context/Memory/Cache results |
| `BAD-CASES-20261206.md` | withdrawal gap, invalid fault test, label conflicts |
| `HUMAN-REVIEW-PACKAGE-20261206.md` | consolidated human review entry point |
| `METRICS-REGISTRY-20261206.csv` | reconciled metrics and resume_eligibility |
| `METRICS-CITABILITY-RECOMMENDATION-20261206.md` | recommended resume metrics |
| `review-index.json` | machine-readable review cohort index |

Runtime evidence lives in `artifacts/final-governance-20261205/runtime/`.
Evaluation evidence lives in `artifacts/final-governance-20261205/eval/`.

## Boundaries

- No real ERP write, no production deployment, no staffed UAT.
- No human review was fabricated. Candidate labels are not gold.
- The 301 formal cases were re-labelled `unknown_provenance`; prior
  `human_confirmed` claims are historical and not usable as formal evidence.
- Historical report label `REAL_API_SYNTHETIC_ENV` (fixture ERP) is not production.
