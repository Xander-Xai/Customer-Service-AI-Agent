# Frozen-50 real-model regression — 2026-12-02

Fresh run of the prepaid 10 dev / 50 frozen manifest on clean `main`
`a18fe3cdd7fd34187e31196a71417dd4bc95c7f8`.

| Field | Value |
|---|---|
| Split | `frozen_test` (50 cases from the frozen manifest) |
| Profile | `D_minimax` (`MiniMax-M3.1-Flash`, `api.minimaxi.com`, `reasoning_effort=minimal`) |
| Dataset | `tests/eval/agent_cases_v2.jsonl`, SHA-256 `42083d18a9e6c2a890d3585fd51ac52cfddf1097d7c5b1349a20f3059f175bea` (301 cases) |
| Manifest | `docs/evaluation/agent-eval-v2-phase1-review-60.csv`, SHA-256 `42ca551a71b469f7d7c441a55a631d282875a6ca295e101639bd48a9c7675713` |
| Environment | `REAL_API_SYNTHETIC_ENV`: real provider, compiled graph, fixture ERP. No real ERP, customer data, notification or refund. |
| Git state | clean (`git_dirty=false`) |
| Result | `overall_status=PASS`; Oracle cases 49/50 (0.980); unique failure `multi_complaint_plus_product_002` (hierarchical degraded → `FAILED`) |

The full raw report is a path-sanitized copy of the run at
`artifacts/eval/agent-eval-v2/frozen_test-20261202T132613Z/report.json`
(gitignored). Model responses are synthetic fixtures. The run is a **previously
exposed regression set**, not an independent blind test. `business_success_rate`
is an Oracle-check pass rate, not a business-resolution rate; token/cost usage
was not completely returned by the provider and remains `NOT_MEASURED`.

Reproduce with an authorized, budgeted credential:

```bash
AGENT_EVAL_REAL_PROVIDER_AUTHORIZED=1 LLM_HTTPX_TRUST_ENV=true \
  make eval-agent-v2 ARGS="--split frozen_test --profile D_minimax --i-authorize-external-calls"
```
