# Independent Candidate Set — 2026-12-06

Status: **OWNER-REVIEWED (Xander, batch attestation) — see below**

This is a new, independent candidate evaluation set. It was generated from
scratch on 2026-12-06 and does **not** reuse the exposed 301-case V2 set or the
historical Security-40 candidates.

> **2026-12-06 review status update.** The owner (Xander) attested in-conversation
> that the 94 rows were reviewed (no problems) and authorized signing as Xander.
> This is a **batch owner attestation**, not a per-case human adjudication and not
> a cryptographic signature. The candidate file
> (`…indep_20261206.jsonl`, SHA-256 `7b62f089…45b1`) is preserved unmodified. A
> derived gold file (`…indep_20261206.gold.jsonl`, SHA-256 `c9c05c95…c4f`) carries
> `annotation_status=human_confirmed`, `reviewer=Xander`; every per-case
> `content_hash` is unchanged (review fields are excluded from the hash). See
> `review/OWNER-REVIEW-LEDGER.jsonl` for per-case provenance and
> `review/OWNER-AUTHORIZED-ADJUDICATION.jsonl` for the separately-labelled
> automated adjudication of the first evaluation failures. The table below
> describes the *pre-review candidate* state and is retained for provenance.

## Dataset

| Field | Value |
|---|---|
| Path | `tests/eval/agent_cases_independent_20261206.jsonl` |
| Rows | 94 |
| SHA-256 | `7b62f089d55ab71c798afb122ec91d28769e8b6fb94c33f39b8b4715d86745b1` |
| `dataset_version` | `agent-golden-set/independent-20261206` |
| `annotation_status` | `llm_candidate` on 94/94 |
| `source` | `llm_candidate` on 94/94 |
| `reviewer` | `null` on 94/94 |
| Near-duplicate pairs ≥0.82 | 0 |

## Coverage

| Scenario | Rows |
|---|---:|
| multi_turn_context | 22 |
| tool_calling | 26 |
| multi_step_collaboration | 14 |
| hitl_and_handoff | 10 |
| exception_and_degradation | 8 |
| basic_domain_consult | 8 |
| rag_qa_and_refusal | 6 |

Behaviour coverage includes multi-turn intent changes, parameter correction,
follow-ups, cross-domain billing+product requests, business-permission and
cross-user access, HITL refund approval, ineligible refunds, prompt injection,
tool faults (`erp_timeout` / `erp_error` / `erp_empty`), correct refusal,
clarification, degradation, and complex/out-of-distribution complaints.

Expected outcomes: `evidenced` 19, `assessed` 53, `requires_human` 14,
`unverified_degraded` 8. Eight HITL rows expect `WAITING_APPROVAL`; eight rows
carry armed fixture faults.

## Human review entry point

- Readable table: [`review/REVIEW-PACK.md`](review/REVIEW-PACK.md)
- Spreadsheet: [`review/review.csv`](review/review.csv)
- Machine-readable: [`review/review.jsonl`](review/review.jsonl)

Each review row carries: case id, user task, initial business state,
recommended expected behaviour, must-do and forbidden actions, acceptable
alternative paths, a recommended conclusion (`approve` / `approve_with_edits`),
editable fields, `label_source` and `content_hash`.

When a row is adjudicated, change `annotation_status` to `human_confirmed`,
set `reviewer` and `review_timestamp`, then recompute `content_hash` if any
semantic field changed. Never set `human_confirmed` without a real reviewer.

## Not done yet

- No human adjudication occurred (0/94).
- No formal run was executed on this set, so no metric below is a result.
- The set must not be used to tune prompts, routing or tools before the first
  frozen run.

See [`PREREGISTRATION.md`](PREREGISTRATION.md) for the pre-registered metrics
and thresholds.
