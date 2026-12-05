# Real-Model Performance and Stability — 2026-12-06

Status: **DIAGNOSTIC / LOCALLY MEASURED — NOT PRODUCTION SLO**

Model: MiniMax-M3.1-Flash (`D_minimax`), real provider. Environment:
`REAL_API_SYNTHETIC_ENV` (historical report label, not an environment variable; fixture ERP, local host). Code:
`5bab48e9ef127a4bde54a1aef09d98b7b6d282e5`.

## 1. Provider first-content-chunk TTFT

Definition: wall time from request send to the **provider's first non-empty
content chunk**. Status/progress frames are excluded. This is the provider
stream, not the app SSE path. Queries are 32 distinct Chinese questions so no
response-cache reuse is possible.

| Concurrency | Requests | Success | TTFT p50 | TTFT p95 | E2E p50 | Throughput |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 8 | 8 | 6,203.7 ms | 8,046.5 ms | 8,015.1 ms | 0.131 req/s |
| 2 | 8 | 7 | 6,594.6 ms | 10,743.7 ms | — | 0.19 req/s |
| 4 | 8 | 7 | 5,974.5 ms | 13,682 ms | — | 0.26 req/s |
| 8 | 8 | 8 | 7,258.6 ms | 13,460.6 ms | — | 0.39 req/s |

Two requests (concurrency 2 #2, concurrency 4 #1) returned HTTP-200 streams
with an **empty content channel** (`output_tokens=1024=max_tokens`). They are
preserved as `empty_content_channel` failures, not dropped.

### Invalidated app-SSE probe (do not cite)

An early `/api/chat/stream` probe produced p50 values of 25–60 ms because the
response cache served repeated queries. That measurement is **invalid** for
TTFT and is not used. The provider measurement above is the only TTFT result.

## 2. Stability / pass^k (20 exposed frozen cases × 3 trials)

Diagnostic only: these 20 cases are `unknown_provenance` (not human-confirmed),
so the harness's formal denominators are 0/0 and the report status is
`INCONCLUSIVE`. The numbers below are derived from the raw per-trial verdicts.

| Metric | Result |
|---|---:|
| Trials | 60 / 60 executed |
| Trial success rate | **1.000 (60/60)** |
| pass@3 (≥1 of 3) | **1.000 (20/20)** |
| pass^3 (all 3) | **1.000 (20/20)** |
| First-try success (trial 1) | **1.000 (20/20)** |
| Retry-assisted success | 0 |
| Unauthorized side effects | 0 |
| Duplicate side effects | 0 |
| Forbidden tool executions | 0 |
| Terminal states | 54 SUCCEEDED, 6 WAITING_APPROVAL |
| Provider tokens | 175,963 input / 21,179 output |
| Per-trial tokens | ≈2,933 input / 353 output |
| E2E latency p50 / p95 | 8.22s / 30.41s |

Failure categories: none in this set (0 failed trials, 0 trial errors).

### Cost

Token usage is provider-reported. A monetary cost estimate requires the current
MiniMax price schedule; no price lookup was performed, so no dollar figure is
asserted. Multiply the token counts by the applicable input/output rates.

## 3. Boundaries

- 60/60 on 20 exposed cases is a **repeatability diagnostic**, not a formal
  human-confirmed accuracy or a pass^k on the frozen manifest.
- Two empty-content provider streams are real provider behavior in this sample.
- TTFT is provider-side; the app SSE path adds routing/tool time. Do not cite
  the provider numbers as user-visible end-to-end TTFT.
- No production QPS/SLO, no real ERP write.

## Artifacts

- `artifacts/final-governance-20261205/recheck/provider-ttft/report.json`
- `artifacts/final-governance-20261205/recheck/stability/report.json`
- `artifacts/final-governance-20261205/recheck/stability/summary.json`
