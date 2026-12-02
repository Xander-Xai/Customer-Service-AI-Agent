# Customer-service agent — scoped demo closeout (2026-12-02)

This is a **separate, earlier-phase repository** with its own code contributions
and metrics. It is not part of the Gaobao Advisor ledger. Scope here is limited
to what still affects the interview demo: approval failure, worker recovery,
and the RAG label gate. No full suite, no 649-case RAG run and no paid call was
repeated.

## Reused receipts (#49 / #50)

- [#49](https://github.com/Xander-Xai/Customer-Service-AI-Agent/issues/49) is
  closed and consolidated into #100: TaskEpisode receipt projection and
  receipt-safe recovery are implemented; production PostgreSQL crash/recovery
  validation with authorized data remains external. PR #89 added the real-PG
  deterministic-fake regression for remote-success → receipt-commit-failure →
  redelivery → no second external call.
- [#50](https://github.com/Xander-Xai/Customer-Service-AI-Agent/pull/50) is
  closed and **not merged**; it was superseded by merged #51/#52 and its old
  draft conflicted with the current runtime. It is not part of the delivered
  demo.
- Frozen 50-case report receipt (read-only, reused):
  `/home/dev/projects/.evidence-archive/customer-service-ai-agent/2026-12-02/frozen-50-final-20261201-report.json`
  (`code_sha fa0a94f1…`, 48/50 before the later withdrawal fix). The single
  failure `hitl_refund_requires_approval_004` is a malformed tool-call that
  never submitted approval; it was kept in the denominator with no unauthorized
  side effect. Local audit receipts:
  `docs/reports/audit/2026-12-02-branch-pr-inventory.md` and
  `docs/reports/audit/2026-12-02-workbench-v071-closeout.md`.

## Scoped re-verification (only demo-impacting paths)

```bash
python3 -m pytest -q --no-cov -o addopts='' \
  'tests/unit/test_agent_eval_v2_oracle.py::TestNegativeCases::test_a_malformed_approval_case_is_not_business_completed' \
  tests/unit/test_hitl_approval.py
# 48 passed in 43.76s
```

- **Approval failure**: the malformed `hitl_refund_requires_approval_004` case
  is still scored as `approval_reached=False`, `business_completed=False` and
  fails the Oracle — it cannot be presented as a completed refund.
- **Worker recovery**: `consume_resume()` returns `None` when no decision
  exists, so recovery cannot bypass approval; approved decisions are consumed
  once. This is the demo-relevant guard.
- **Not re-run**: `tests/integration/runtime/test_hitl_resume_fault_injection.py`
  requires `TEST_DISTRIBUTED_DB_URL` (unset here). Real PostgreSQL crash/kill
  recovery and ERP reconciliation remain external under #100; the unit guard
  above is not a substitute for that acceptance.

## RAG: labels first, then evaluation

The shipped 649-query benchmark has **no valid relevance judgements**, so its
Hit/MRR numbers are not evidence. No RAG scoring was run in this closeout.

A candidate review pack was prepared (previous round's uncommitted work,
preserved in the primary checkout, not overwritten here):
`tests/eval/gold_labels/candidate_review_20261202.jsonl` — 26 unique
`(query_id, doc_id)` rows, all `DRAFT_UNVERIFIED` /
`annotation_method=llm_suggested`, `relevance_grade=null`, `reviewed_at=null`.
Every row carries a real corpus `doc_id`, the `corpus_hash`, a verbatim
`evidence_span` and a per-row `review_question`; the generator does not call a
retriever, embedding model or provider and emits no retrieval score.

```bash
python3 scripts/validate_gold_labels.py tests/eval/gold_labels/candidate_review_20261202.jsonl \
  --corpus data/knowledge_base/knowledge_base_5000.jsonl
# OK: 26 records satisfy rag-gold-label/v1; DRAFT_UNVERIFIED=26

make rag-gold-reviewed-status GOLD_LABELS=tests/eval/gold_labels/candidate_review_20261202.jsonl
# status=NOT_MEASURABLE (0 judged queries, 0 recall-eligible, 26 excluded)
```

Therefore `make rag-gold-reviewed-eval` and `make rag-eval-649` stay **not run**.
Release condition: a named human reviewer sets each row to `JUDGED` with a
0–3 grade and `reviewed_at`, or `EXCLUDED`/`UNDETERMINABLE` with a reason; then
re-run the status gate and only then the reviewed-gold evaluation with the full
denominator. Candidate model answers are never promoted to gold.

### Candidate generation policy for missing scenarios

Only scenarios absent from valid labels are candidates. Generation uses the
authorized/synthetic corpus only. Each row must carry: source (`doc_id` +
`corpus_hash` + verbatim span), an expected review result, and a failure
criterion; rows are deduplicated by `(query_id, doc_id)`; a candidate is frozen
only after named human review. The current 26 rows map to these expectations:

| Scenario | Query IDs | Expected result / failure criterion |
|---|---|---|
| policy (6) | `cand_policy_01`–`cand_policy_06` | JUDGED 0–3 only if the cited FAQ/regulation directly answers the policy question; fail/exclude if it only shares wording or gives no answer |
| product (5) | `cand_product_07`–`cand_product_11` | Relevant only if the document gives the requested product/skin-type recommendation; otherwise EXCLUDED |
| rewrite (5) | `cand_rewrite_12`–`cand_rewrite_16` | Relevant only if the underlying document actually answers the paraphrased question; a lexical paraphrase match alone is a failure |
| near_distractor (5) | `cand_near_distractor_17`–`cand_near_distractor_21` | Must be judged low/excluded when the document addresses a different object despite near-identical phrasing; grading it relevant is the failure case |
| no_answer (5) | `cand_no_answer_22`–`cand_no_answer_26` | Must be `EXCLUDED`/`UNDETERMINABLE`; a non-zero relevance grade is the failure case |

## Boundaries

Synthetic/engineering evidence only. Real ERP/PostgreSQL recovery, staffed UAT,
data authorization and the 649-case RAG quality number remain open. Code and
metrics in this report belong to `Customer-Service-AI-Agent`, not to Gaobao.
