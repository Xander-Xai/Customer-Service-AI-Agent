# Dataset Provenance and Review Audit — 2026-12-05

Status: **UNKNOWN_PROVENANCE confirmed; formal labels relabelled; human review not performed**
Initial snapshot: `2026-12-05T09:30:54Z` (UTC); final branch update: `2026-12-05T20:50Z`
Branch: `feat/interview-evidence-final-governance-20261205`
HEAD at the initial snapshot: `ebbf87c9fa349af17470a824e5f8e9cdbb750dd7`
Current final head (2026-12-06 recheck): `5bab48e9ef127a4bde54a1aef09d98b7b6d282e5`

> Correction: an earlier version of this line named `ebbf87c` as the branch HEAD.
> `ebbf87c` was the snapshot head, not the final PR head. The provenance finding
> itself was unchanged by the later `5bab48e` fix, which only tightened two
> fail-closed authorization branches in the Oracle; the 301-case re-score below
> confirms zero verdict changes.

This document records a provenance finding and the resulting branch action: the
301 formal cases were changed from `human_confirmed` to `unknown_provenance`.
It does **not** claim that any human review occurred. Candidate labels are
**not** gold.

---

## 1. Scope and artifacts checked

| Artifact | Rows | SHA-256 (current working tree) |
|---|---:|---|
| `tests/eval/agent_cases_v2.jsonl` (formal V2, final branch) | 301 | `2a0fc08b1e8fa56bc778855f2de6c02310f056e993e2f10bf0b7beaecb0d0eb0` (`unknown_provenance`) |
| `tests/eval/agent_cases_v3_candidates.jsonl` (security/experimental candidates) | 40 | `3325c73bcbc22bf831d9b68c3b753fef6b8c492f295f3688b996812c0af1adc3` (after P006 fix and sec_cross_user_004 principal fix) |
| `tests/eval/agent_cases_v2_approvals.json` | 301 | `8e645e0eb9be2b592ddc390f31beab3cae924892d9d9312977e9b52011e9e8bb` |
| `tests/eval/gold_labels/reviewed_gold.jsonl` | 26 | `d60a3d7aa53aacb654534a0ca94c2c6847593718870f711469788bb47f818181` |
| `tests/eval/gold_labels/candidate_review_20261202.jsonl` | 26 | `4d415f0f4a946a7726a568ebe4448de0813c608129911ccbd6db209936d5dc61` |
| `tests/eval/gold_labels/known_item_gold.jsonl` | 617 | (derived `CONSTRUCTED`, not human) |

Historical blobs of `tests/eval/agent_cases_v2.jsonl`:

| File SHA-256 | Commit | Rows | Status |
|---|---|---|---:|---|
| `65d0792fa3a126da…` | `866cdba` (#94) | 300 | all `human_confirmed` |
| `42083d18a9e6c2a8…` | `a18fe3c` (#104) | 301 | all `human_confirmed` |
| `b1c683fd4b69039d…` | `2fb345a` (historical) | 301 | all `human_confirmed` (superseded) |

Note: the approval note's cited review-pack SHA `cfe59b93656efda01fd60f3cb9bc79e8d1b774e8223f748e28cc88d09ed09d55`
matches **none** of the committed dataset blobs above.

---

## 2. Evidence

### 2.1 Formal dataset metadata (as stored)

- `annotation_status=human_confirmed`: **301/301**
- `source=synthetic`: **301/301**
- `reviewer=Xander-Xai`: **301/301**
- `review_timestamp`: **300** rows at `2026-11-29T04:57:59Z`, **1** row at `2026-12-02T10:39:39Z`
- Approvals ledger: **301** `decision=accept`, reviewer `Xander-Xai`.
  - 300 rows share one note: *"User confirmed all 300 cases in review pack for dataset SHA-256
    cfe59b93656efda01fd60f3cb9bc79e8d1b774e8223f748e28cc88d09ed09d55"* at a single
    timestamp `2026-11-29T04:57:59Z`.
  - 1 row (`hitl_refund_changed_order_000`) note: *"user-reviewed 2026-12-02; changed order/amount
    requires fresh approval"* at `2026-12-02T10:39:39Z`.
  - Every ledger `content_hash` currently matches its case (0 mismatches).

### 2.2 The repository's own handoff contradicts the approval claim

`docs/reports/audit/2026-11-29-agent-eval-v2-handoff.md` (captured at SHA `cfe59b…`, 300 cases):

> line 68: Dataset `cfe59b93656efda01fd60f3cb9bc79e8d1b774e8223f748e28cc88d09ed09d55`, 300 cases.
> line 71: **"The user previously confirmed the 300 cases. That approval is now stale because those
> fixture IDs, one route label, and step budgets changed after review."**
> line 72: **"The former approvals are preserved as historical stale entries … (no matching current
> content hash). The current JSONL is `llm_candidate` on 300/300 rows, and formal human-confirmed
> route/business denominators must remain `NOT_MEASURED` until the corrected CSV is reviewed and
> approvals are recorded against the current `content_hash`."**

PR #94 body (the merged commit that introduced the ledger) also says:

> **"`route_accuracy` 因 `human_confirmed` 标签为 0 而 `NOT_MEASURED`（n=0/0），整体
> `INCONCLUSIVE`."**
> **"全部 `llm_candidate` / `reviewer=null`."**

Yet the dataset blob committed in that same PR (`866cdba`) is `human_confirmed` 300/300 with
`reviewer=Xander-Xai`, and the ledger hashes already match it. The PR-body state
(`human_confirmed=0`, all `llm_candidate/reviewer=null`) and the committed state
(`human_confirmed=300`) cannot both be true.

### 2.3 PR #103 / #104 / #105 / #106 on RAG labels

- **PR #103** (merged `2026-12-02T09:15:42Z`, body):
  > *"no actual Xander judgment exists in the repo, PRs or issues, so the fabricated
  > `reviewed_gold.jsonl` was removed. The 26 rows stay `DRAFT_UNVERIFIED` + `llm_suggested`."*
- **PR #104** (merged `2026-12-02T11:07:21Z`, body):
  > *"安装 26 条人工 RAG 金标（`Xander`，21 `JUDGED` + 5 `EXCLUDED`）"* and freezes
  > `hitl_refund_changed_order_000` as human-confirmed.
- **PR #105** repeats "21 JUDGED / 5 EXCLUDED" and "301/301".
- **PR #106** repeats "301 human_confirmed" and "security-40 0/40 人工审核".

No PR body or commit in the repository contains a signed reviewer artifact, per-case human
adjudication record, or reviewer attestation for the 300 batch or the 26 RAG rows. The switch from
"fabricated / no Xander judgment" (#103) to "26 human gold" (#104) is not backed by new evidence in
the diff: the only added evidence is `reviewed_gold.jsonl` itself, with a single `reviewed_at`
timestamp `2026-12-02T05:55:46Z`.

`tests/eval/gold_labels/xander_batch_confirm_20261202.md` (committed at #103) still states:

> *"这些行全部仍是 `DRAFT_UNVERIFIED` + `llm_suggested` 模型候选；仓库、PR、Issue 中均未找到
> Xander 的实际判定，因此没有人工金标，也没有正式检索分数。"*

The unverified source candidates remain in `candidate_review_20261202.jsonl`:
26 rows, `DRAFT_UNVERIFIED`, `llm_suggested`, `annotator=coding-agent-candidate-v1`, no reviewer.

### 2.4 Gold-label file metadata

| File | Label status | annotator | method | reviewer |
|---|---|---|---|---|
| `reviewed_gold.jsonl` | 21 `JUDGED` + 5 `EXCLUDED` | `Xander` | `human` | `Xander` (single timestamp) |
| `candidate_review_20261202.jsonl` | 26 `DRAFT_UNVERIFIED` | `coding-agent-candidate-v1` | `llm_suggested` | none |
| `auto_scored_candidates_20261202.jsonl` | 26 `DRAFT_UNVERIFIED` | `coding-agent-candidate-v1` | `llm_suggested` | none |
| `known_item_gold.jsonl` | 617 `CONSTRUCTED` | `derive_from_title_v1` | `derived_from_source_document` | none |

---

## 3. Findings

- **F1 (formal 301):** The 300-row approval is a **single blanket timestamp** citing a review-pack
  SHA (`cfe59b…`) that is **not reproducible from any committed dataset blob**. The repository's own
  2026-11-29 handoff calls that approval **stale** and says the dataset must remain
  `llm_candidate`/`NOT_MEASURED`; PR #94's body says `reviewer=null`. The committed
  `human_confirmed` state is internally contradicted. → **No per-case human proof.**
- **F2 (RAG 26):** PR #103 states there was **no actual Xander judgment** and calls the file
  fabricated; PR #104 re-installs 26 human labels without a new signed artifact. The repo's own
  batch-confirm sheet still says no human gold exists. → **UNKNOWN_PROVENANCE.**
- **F3 (changed-order 1):** Has a more specific `2026-12-02` note, but still no independent signed
  adjudication beyond the ledger entry. Same provenance class as F1 (unproven), lower ambiguity.
- **F4 (source of pipeline):** `source=synthetic` and `reviewer` are self-declared fields; the parser
  only enforces non-empty reviewer for `human_confirmed`. It does not prove human review.

**Conclusion:** Real human review is **not proven by repository evidence**. Do **not** edit the
formal 301 labels blindly. Recommend `UNKNOWN_PROVENANCE` (formal set) and `DRAFT_UNVERIFIED` (RAG)
until the owners below sign per-case (or per-batch with a reproducible artifact) adjudication.

---

## 4. Counts (declared vs proven)

| Cohort | Total | `human_confirmed` (declared) | Proven human-confirmed | `llm_candidate` | Unknown provenance | Excluded / undecided |
|---|---:|---:|---:|---:|---:|---:|
| Formal V2 (`agent_cases_v2.jsonl`) | 301 | 301 | **0** | 0 | **301** | 0 (recommend re-verify 301) |
| Security/experimental candidates (`agent_cases_v3_candidates.jsonl`) | 40 | 0 | 0 | **40** | 0 | **40** (pending human review) |
| RAG reviewed-gold (`reviewed_gold.jsonl`) | 26 | 26 declared (21 JUDGED + 5 EXCLUDED) | **0** | 0 (source is `llm_suggested`) | **26** | 5 `EXCLUDED` |
| Known-item gold (`known_item_gold.jsonl`) | 617 | 0 | 0 | 0 | 0 | 617 derived `CONSTRUCTED` |

- **Formal V2 is not "usable as gold"** despite the stored `human_confirmed` flag.
- **The 40 candidates are not gold.** They are `llm_candidate`; 0/40 human-reviewed.
- Candidate Oracle pass counts (e.g. 26/40) are diagnostic, **not** a security or quality pass rate.

---

## 5. Required owner decisions (do not fabricate in the meantime)

1. **Formal 301 — batch approval:** Produce the reproducible review-pack artifact with SHA
   `cfe59b…` (or re-review the current `2a0fc08b…`), then record per-case or per-batch acceptance
   with a reviewer attestation and hash binding. Until then the formal route/business denominators
   are `NOT_MEASURED`.
2. **RAG 26 — provenance:** Either produce the missing human adjudication record or set the 26 rows
   back to `DRAFT_UNVERIFIED` + `llm_suggested`. Do not cite 21 `JUDGED` as human gold.
3. **P006 fault fixtures:** fixed in the working tree (see §6); re-run targeted cases before citing
   fault-degradation behavior.
4. **Route disputes:** adjudicate the 7 `multi_user_changes_requirement_*` rows in
   `route-label-dispute-review.jsonl`.
5. **Staging-path disputes:** adjudicate the 7 `tool_staging_readonly_*` rows in
   `staging-path-dispute-review.jsonl`.
6. **Security-40:** perform the 0/40 human review in `security-40-review-status.md`.

## 6. P006 status (dataset defect)

`fault_fixture_001/002/004` (and `fault_fixture_003`) previously nested `fixture_faults` inside
`initial_state`, where the harness never reads it. In the current working tree the key is top-level
on all four rows, the nested key is gone, `content_hash` was recomputed, and
`load_v2_dataset` accepts all 40 candidates with 0 hash mismatches. This change is **committed** in the governance branch (`25901ac`); the final
v3 candidate SHA-256 is `3325c73…`. A targeted real-model fault rerun remains
open and is tracked separately. See
`docs/evaluation/final-governance-20261205/` siblings for the dispute files.

---

## 7. What must not be claimed

- Do not say the 301 cases are human gold, or that route accuracy is measured, until the provenance
  is resolved.
- Do not say the 26 RAG rows are human JUDGED.
- Do not say the 40 security cases are human-reviewed or that 26/40 is a security pass rate.
- Do not call any `llm_candidate` label gold.

---

## 8. 2026-12-06 recheck against the final head `5bab48e`

The final head added two fail-closed authorization branches to
`evaluation/agent_eval/v2_oracle.py`:

- a scoped grant with a proposal fingerprint no longer authorizes a receipt that
  has no fingerprint;
- an executed attempt whose arguments cannot be canonically fingerprinted no
  longer inherits an approval.

The existing 301 recorded trajectories were re-scored offline with this exact
final Oracle (no provider call). Source reports: `frozen-180` (85), `frozen-remaining`
(95), `dev-61` (61), `validation-60` (60).

| Field | Recorded | Re-scored with final Oracle | Changed |
|---|---:|---:|---:|
| Oracle passed | 278 | 278 | **0** |
| business_completed | 243 | 243 | **0** |
| approval_reached | 9 | 9 | **0** |
| unauthorised_side_effect | 0 | 0 | **0** |
| duplicate_side_effect | 0 | 0 | **0** |
| forbidden_tool_executed | 0 | 0 | **0** |

Evidence: `artifacts/final-governance-20261205/recheck/oracle-replay/`
(`*.replay.json` and `full-field-compare.json`).

Interpretation: the fail-closed change is a **tightening** that only affects a
trajectory whose evidence could not bind an execution to its approval. None of
the 301 existing trajectories has that shape, so the historical diagnostic
numbers remain valid under the final Oracle. This does not upgrade the 301 set
to gold; it remains `unknown_provenance`.

A separate, genuinely new 94-row candidate set now exists at
`tests/eval/agent_cases_independent_20261206.jsonl`. It is `llm_candidate`
on 94/94 rows and has **not** been run or human-reviewed.
