# RAG-26 Provenance Decision — 2026-12-06

Status: **DECISION REQUIRED — DEFAULT IS NOT GOLD**

Cohort: 26 RAG rows.

| File | Rows | Stored status | Annotator |
|---|---:|---|---|
| `tests/eval/gold_labels/reviewed_gold.jsonl` | 26 | 21 `JUDGED` + 5 `EXCLUDED` | `Xander` |
| `tests/eval/gold_labels/candidate_review_20261202.jsonl` | 26 | 26 `DRAFT_UNVERIFIED` | `coding-agent-candidate-v1` |

## Finding

The repository contains **no signed per-case human adjudication record** for
these 26 rows. PR #103 removed the file as fabricated; PR #104 reinstalled it
with a single `reviewed_at` timestamp and no new signed artifact. The batch
confirmation sheet still says the rows are `DRAFT_UNVERIFIED` + `llm_suggested`.

Therefore the 21 `JUDGED` / 5 `EXCLUDED` labels are `UNKNOWN_PROVENANCE`, not
human gold.

## Options

**A. Produce the signed adjudication (owner action).**
Provide a per-case record or a per-batch artifact with a reproducible hash and a
reviewer attestation. Then `reviewed_gold.jsonl` may be used, and only then.

**B. Keep the rows `DRAFT_UNVERIFIED` / `UNKNOWN_PROVENANCE` (recommended).**
Do not use them in a formal RAG metric. Keep them for coverage and diagnostics.
This is the default until A is satisfied.

## Recommended disposition

Choose **B** now. If the owner later provides A, re-run the RAG reviewed-gold
evaluation against the signed artifact; do not retroactively cite the old
`reviewed_gold.jsonl` as if it had been signed.

## What must not be claimed

- “21 JUDGED / 5 EXCLUDED human gold.”
- Any formal RAG Recall/NDCG denominator using these 26 rows.
- That the signed record exists when it does not.
