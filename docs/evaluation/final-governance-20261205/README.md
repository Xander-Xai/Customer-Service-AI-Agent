# 2026-12-05 证据定向治理（B+）

Status: **IN_PROGRESS / final diagnostic evidence pending**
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
| `security-40-review-status.md` | 40 security candidates, 0/40 human review, fixed cross-user row |
| `DOCUMENTATION-CONSISTENCY-AUDIT.md` | Date/SHA/metric/doc drift findings |

Runtime evidence lives in `artifacts/final-governance-20261205/runtime/`.
Evaluation evidence lives in `artifacts/final-governance-20261205/eval/`.

## Boundaries

- No real ERP write, no production deployment, no staffed UAT.
- No human review was fabricated. Candidate labels are not gold.
- The 301 formal cases were re-labelled `unknown_provenance`; prior
  `human_confirmed` claims are historical and not usable as formal evidence.
- Historical report label `REAL_API_SYNTHETIC_ENV` (fixture ERP) is not production.
