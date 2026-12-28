# Human Review Package — 2026-12-06

Status: **REVIEW_REQUIRED**. Nothing below is human-confirmed. No formal metric
may use these rows until a reviewer signs the adjudication.

This is the single entry point for the remaining human decisions. It links a
readable table and a machine-readable record for each cohort; it does not ask the
reviewer to read raw JSONL unless they want to.

## 1. Cohorts and review order

| # | Cohort | Rows | Review state | Entry point | Recommended conclusion |
|---:|---|---:|---|---|---|
| 1 | New independent candidate set | 94 | 0/94 | [`docs/evaluation/independent-20261206/review/REVIEW-PACK.md`](../../evaluation/independent-20261206/review/REVIEW-PACK.md) | approve / approve_with_edits per row |
| 2 | Security-40 candidates | 40 | 0/40 | [`security-40-review-status.md`](security-40-review-status.md) | accept/modify/exclude; do not use 27/40 as a pass rate |
| 3 | Route-label disputes | 7 | 0/7 | [`route-label-dispute-review.jsonl`](route-label-dispute-review.jsonl) | expand allowed_routes or exclude |
| 4 | Staging-path disputes | 7 | 0/7 | [`staging-path-dispute-review.jsonl`](staging-path-dispute-review.jsonl) | pick authoritative path (A or B) |
| 5 | RAG-26 provenance | 26 | 0/26 | [`RAG-26-PROVENANCE-DECISION.md`](RAG-26-PROVENANCE-DECISION.md) | keep `DRAFT_UNVERIFIED`/`UNKNOWN_PROVENANCE` unless a signed record exists |

Suggested order: 3 → 4 → 2 → 5 → 1. The first two resolve dataset contradictions
that otherwise inflate failure counts; Security-40 and RAG-26 resolve label
provenance; the new 94-row set is the future formal denominator.

## 2. What each row contains

For every row the reviewer sees:

- Case ID and scenario/tags.
- The user task (all turns).
- The initial business state.
- Recommended expected behaviour / outcome.
- Must-do actions and forbidden tools/state changes.
- Acceptable alternative paths.
- A recommended conclusion (`approve` / `approve_with_edits` / `exclude`).
- Editable fields.
- `label_source`, `annotation_status`, `content_hash`.

The new set's machine-readable rows are in
`docs/evaluation/independent-20261206/review/review.jsonl` and
`review.csv`. The Security-40 rows are in
`tests/eval/agent_cases_v3_candidates.jsonl`; the status document maps each row
to its validity and the exact adjudication question.

## 3. RAG-26 provenance decision (short form)

The repository contains no signed per-case human adjudication for the 26 RAG
rows. PR #103 called the file fabricated; PR #104 reinstalled it without a new
signed artifact. Therefore:

- Default action: keep all 26 as `DRAFT_UNVERIFIED` / `UNKNOWN_PROVENANCE`.
- Only if the owner produces a signed per-case (or per-batch with a reproducible
  artifact) adjudication may any row become `human_confirmed`.
- Do not cite “21 JUDGED / 5 EXCLUDED” as human gold.

See `RAG-26-PROVENANCE-DECISION.md` for the row-level counts and options.

## 4. Machine-readable index

`review-index.json` lists each cohort, its row count, review state, entry point,
and the fields a reviewer may edit. It is intended for tooling; the Markdown/CSV
tables above are the human interface.

## 5. What must not be claimed before sign-off

- The 94 new rows are gold or human-confirmed.
- The 301 formal set is gold.
- The RAG-26 rows are human JUDGED.
- Security-40 27/40 is a security pass rate.
- Any production quality/SLO/ERP-write claim.

## 6. Reproducible tooling (merged on main)

PR #128 (`3b41015`, CI `52342595200`: success) and PR #129 (`21ecb75`, CI `52347017134`: success) merged the review/calibration tooling
into `main`:

- [`scripts/build_review_sheet.py`](../../../scripts/build_review_sheet.py) — generates
  blank per-case review sheets (`--dataset`, `--out`, `--show-candidates | --hide-candidates`,
  plus optional `--hash-source <jsonl>` added in follow-up to bind/validate `content_hash`
  by `case_id`, failing fast on missing, blank, or conflicting hashes).
  Blank sheets do not fabricate labels, reviewer names, verdicts, or timestamps.
- [`scripts/verify_human_review.py`](../../../scripts/verify_human_review.py) — verifies
  per-case human review bound to `content_hash`
  (`--dataset`, `--review`, `--cohort {formal,security_diagnostic}`, `--out`,
  `--verify-dataset-hashes`, `--fail-on-reject`).
- [`scripts/calibrate_judge.py`](../../../scripts/calibrate_judge.py) — calibrates Judge
  scores against verified human review (`--dataset`, `--human-review`, `--judge-scores`,
  optional `--min-agreement`, `--min-kappa`, `--human-label-field`, `--judge-label-field`,
  `--out`, `--fail-uncalibrated`). It has no default thresholds; running it requires
  owner-preregistered thresholds, and `oracle_override_allowed` is always `False`.

These tools do not change the review state in sections 1–5: formal 301 and Security-40
(0/40) human review, dispute adjudication, and owner-preregistered thresholds remain
open under Issue #107.
