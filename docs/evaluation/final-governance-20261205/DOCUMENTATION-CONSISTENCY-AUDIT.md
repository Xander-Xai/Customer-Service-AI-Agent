> **POST-AUDIT NOTE (2026-12-05T20:50Z)**: this is a dated 09:58Z audit snapshot. Since then README v1.3.0, `v1.3.0.md`, cache default/wiring and 301 provenance were fixed in the branch. Treat the conflict list as the then-current finding, not final state.

# Documentation Consistency Audit — Final Governance Round

> Status: **READ_ONLY_AUDIT_REPORT** (no main docs, code, git refs, PRs or Issues changed).
> Workspace: `/home/dev/projects/customer-service-final-governance-20261205`
> Report written: `docs/evaluation/final-governance-20261205/DOCUMENTATION-CONSISTENCY-AUDIT.md`
> Check time: **2026-12-05T09:58Z** (UTC; local shell 17:58 +08:00).
> Inputs: `/mnt/d/AuditReports/customer-service-agent-full-spectrum-audit-20261205T054054Z/{01,16,24}` and the repository docs at the SHAs below.

## 0. Audit-script result (requested)

Command run from this worktree:

```bash
/home/dev/projects/customer-service-ai-agent/.venv/bin/python scripts/audit_doc_consistency.py
```

| Item | Result |
|---|---|
| Exit code | **0** |
| Documents checked | 103 active documents |
| Output verdict | `OK: checked 103 active documents — …` |

**Important:** exit 0 does **not** mean the conflicts below are absent. The script passed while `README.md:314` still says v1.2.1, `docs/reference/configuration.md:27` still says the cache fallback default is `true`, and every "301/301 human_confirmed" line is stale after local commit `69d3614`. I verified the script has no check for: `v1.2.1`/`v1.3.0`, `42083d18`/`b1c683fd`/`2a0fc08b`, `human_confirmed`, `CACHE_FALLBACK_ENABLED`, or `unknown_provenance`. The passing audit is therefore necessary but not sufficient evidence of doc consistency.

Environment noise from the audit invocation (not repo state): SQLite `data/csai.db`, Redis unavailable → in-memory JWT blacklist, OTel disabled, `API_KEY_ENABLED=false` warning. Do not quote these as current runtime facts.

## 1. Verified facts / SHA roles (do not merge these)

| Fact | Value | Evidence |
|---|---|---|
| Local branch | `feat/interview-evidence-final-governance-20261205` | `git branch --show-current` |
| Local HEAD | `69d36149ed03da7e5ceb4ae40b6cb43ad7c447f3` | `git rev-parse HEAD` |
| `origin/main` | `eb8daf261d52df907ef94d57e97e7b756ad94dff` | `git ls-remote origin refs/heads/main` |
| Latest GitHub Release | `v1.3.0`, published `2026-12-05T05:07:48Z`, **Latest** | `gh release list`, `gh release view v1.3.0` |
| v1.3.0 tag target | `eb8daf2` | `git ls-remote --tags origin` |
| Previous release | `v1.2.1`, published `2026-12-02T19:28:14Z`, tag `7065afa` | `gh release list`, `git ls-remote --tags origin` |
| PR #106 | MERGED; base `main`; head `1868294…`; merge commit `eb8daf2…`; merged `2026-12-05T04:50:34Z` | `gh pr view 106` |
| Open PRs | 0 | `gh pr list --state open` |
| Open Issues | only `#100` (OPEN) | `gh issue view 100` |
| CI for `eb8daf2` | 12 success, 1 skipped (`deploy` by design) | `gh api .../check-runs` |
| CI for `1868294` / `365987f` | 11 success, 2 skipped each | `gh api .../check-runs` |
| `69d3614` on GitHub | **No commit found (HTTP 422)** — local only, not on `origin/main` | `gh api commits/69d3614/check-runs` |
| Local vs remote | HEAD is one local commit **after** `eb8daf2`; remote main stays at `eb8daf2` | `git log --oneline eb8daf2..HEAD` |

### 1.1 SHA role ledger

| SHA | Role | Do **not** call it |
|---|---|---|
| `a18fe3c` | 2026-12-02 frozen-50 historical run; dataset `42083d18…` | current main |
| `106dfa8` | 2026-12-05 **formal real-model evaluation code SHA** (`git_dirty=false`) | PR candidate / release |
| `156dba8` | clean-SHA results/docs commit | release |
| `1ccf6a7` | V1 phrase CI fix, zero hits in 301/40 case text | re-run / new scores |
| `365987f` | post-evaluation CI-fix head | "final candidate" or release head |
| `1868294` | PR #106 **delivery head** | release / merged main |
| `eb8daf2` | PR #106 **merge commit = v1.3.0 = `origin/main`** | evaluation SHA |
| `69d3614` | **local-only** final-governance commit after the release; dataset `2a0fc08b…`, 301 `unknown_provenance` | `main`, released, CI-verified |
| `7065afa` | v1.2.1 baseline (local `main` is behind) | current `origin/main` |

## 2. Dataset / provenance facts (the 2026-12-05 governance blocker)

Command evidence:

| Ref | `tests/eval/agent_cases_v2.jsonl` SHA-256 | Provenance |
|---|---|---|
| `a18fe3c` | `42083d18a9e6c2a890d3585fd51ac52cfddf1097d7c5b1349a20f3059f175bea` | 301 `human_confirmed` (historical claim) |
| `106dfa8` / `eb8daf2` | `b1c683fd4b69039dd014d35dcc5212872f22f2ab315373064079dd4e6ceffd9d` | 301 `human_confirmed` (historical claim used by clean-SHA reports) |
| `69d3614` (local HEAD) | `2a0fc08b1e8fa56bc778855f2de6c02310f056e993e2f10bf0b7beaecb0d0eb0` | **301 `unknown_provenance`**, source `synthetic` |

At HEAD `69d3614`:

- All 301 rows have `annotation_status=unknown_provenance` (counted directly from the JSONL).
- `tests/eval/agent_cases_v2_approvals.json` still contains 301 `accept` records with a reviewer, but the record note says *"User confirmed all 300 cases…"*; commit `69d3614` states **"no human review was reproducible from the repository evidence"**.
- Therefore **formal human-confirmed metrics must remain `NOT_MEASURED`** (route accuracy, formal human-confirmed denominators, and any "301/301 human_confirmed" claim). The measured split scores are diagnostic over synthetic cases with unresolved label provenance, not formal human-confirmed acceptance.
- `69d3614` also changed gate semantics (`v2_metrics.py`: adds `MEASURED`, makes a failed gate never hidden by an unmeasured one, and stops treating an unthresholded diagnostic as `PASS`). Historical "frozen-50 PASS" was produced under the prior semantics; re-label it as historical and re-evaluate before citing it under the new contract.
- Because `69d3614` is **not on `origin/main`**, main-branch docs must not cite `69d3614`/`2a0fc08b` as current until the commit is merged. Until then, treat it as a branch-local governance finding.

## 3. Prioritized conflict register (file:line → exact fix)

### P0 — immediately visible / factually wrong

| # | File:line | Current claim | Verified reality | Recommended edit |
|---|---|---|---|---|
| P0-1 | `README.md:314` | "当前最新公开 release 为 `v1.2.1`" | v1.3.0 is Latest; tag `eb8daf2`, published 2026-12-05 | Replace with `v1.3.0` + `eb8daf2…`; add link to a new `docs/reports/releases/v1.3.0.md`; keep v1.2.1 as prior release |
| P0-2 | `docs/reference/current-state.md:15-19,44` | "候选 SHA `106dfa8…`，PR #106 候选"; "候选 SHA" | `106dfa8` is the formal evaluation SHA; PR #106 is MERGED at `eb8daf2`; v1.3.0 released | Rename section to "正式评测 SHA `106dfa8…`"; add the four-role SHA ledger; state PR #106 merged → `eb8daf2` → v1.3.0; state `69d3614` is local-only |
| P0-3 | `docs/reference/current-state.md:81-82` | Live voice: "`origin/main` = `7065afa…`，与本地 HEAD 一致；v1.2.1 为最新 Release" | `origin/main` = `eb8daf2`; v1.3.0 is Latest; local `main` is behind | Prefix as dated **2026-12-03 snapshot**; replace the live claims with current `origin/main`/release roles (or remove the live voice entirely) |
| P0-4 | `docs/evaluation/final-20261205/EVIDENCE-INDEX.md:13` | "最终候选 head（PR #106） = `365987f`" | `1868294` is PR #106 delivery head; `eb8daf2` is merge/release | Split into: delivery `1868294`, post-eval CI head `365987f`, release/merge `eb8daf2` |
| P0-5 | `docs/reference/agent-evaluation.md:14,316,374,591-592`; `docs/production-readiness.md:92`; `README.md:185`; `docs/reference/current-state.md:187`; `docs/evaluation/final-20261205/EVIDENCE-INDEX.md:17`; `docs/evaluation/final-20261205/CLEAN-SHA-RESULTS.md:15` | "301/301 human_confirmed" | At `69d3614` all 301 are `unknown_provenance`; formal human-confirmed denominator = 0 | Replace with: "301/301 were previously labelled `human_confirmed`; as of `69d3614` they are `unknown_provenance`; formal human-confirmed metrics `NOT_MEASURED` pending provenance reconciliation. Prior split scores are diagnostic." Do not merge into main docs until `69d3614` is merged or the statement is branch-scoped |
| P0-6 | `docs/reference/configuration.md:27` | `CACHE_FALLBACK_ENABLED` default `true` | `core/config.py:335` fallback is `false`; `docs/limitations.md:71` also says default false; **but** `core/container.py:65` constructs `ResponseCache()` with its default `fallback_enabled=True`, and `core/container.py:838` early-returns so the DI full cache/config is never applied | Do **not** simply flip the doc to `false`. Record both layers: intended config fallback = `false` (`core/config.py:335`); current effective runtime in `ServiceContainer` = `true` because of the `core/container.py:65` + `:838` wiring defect. Recommend a code fix first; until then the doc must say the config knob is not authoritative at runtime |
| P0-7 | `README.md:16` vs `README.md:202` | "所有报告 `overall_status=INCONCLUSIVE`" vs "`overall_status = PASS`" (frozen-50) | They are different batches: 2026-12-05 clean-SHA vs 2026-12-02 `a18fe3c` frozen-50 | Scope line 16 to "所有 **2026-12-05 clean-SHA** 报告"; label the frozen-50 PASS as historical, prior-gate-semantics, exposed regression set |
| P0-8 | `docs/architecture.md:326`; `docs/decisions/009-distributed-agent-runtime.md:88-91` | ~70 metrics registered but standard `/metrics` "未接"; DLQ alert "仍未实现" | `docs/reference/current-state.md:735-765` and `docs/production-readiness.md:62` say `/metrics` is serialized and `AgentRunDeadLetterDetected` actually FIRES under real Prometheus; Alertmanager delivery remains `NOT_VERIFIED` | Update architecture/ADR to "exposed and VERIFIED_LOCAL; Alertmanager webhook/SMTP delivery, full-stack end-to-end and Grafana rendering are NOT_VERIFIED"; add a superseding note to ADR-009 |

### P1 — consistency / scope errors that invite interview follow-ups

| # | File:line | Current claim | Verified reality | Recommended edit |
|---|---|---|---|---|
| P1-1 | `README.md:184`; `docs/reference/current-state.md:186`; `docs/reference/agent-evaluation.md:13,373,651`; `docs/production-readiness.md:92`; `EVIDENCE-INDEX.md:17`; `CLEAN-SHA-RESULTS.md:15` | Current dataset SHA is `42083d18…` (some places `b1c683fd…`) | `42083d18` = `a18fe3c` historical; `b1c683fd` = `106dfa8`/`eb8daf2` clean eval; `2a0fc08b` = `69d3614` local `unknown_provenance` | Use a 3-row SHA table; never call any of them "current" without naming the ref/role |
| P1-2 | `docs/reference/current-state.md:378-379,394-396` | 300 cases / 40 families / dev 60 / SHA `65d0792…` / 300/300 confirmed | Same file elsewhere says 301 / 41 families / 61+60+180 / `42083d18…`; code/data have 301 | Mark the 300/40 block as a dated snapshot, or reconcile to 301/41 (after provenance decision) |
| P1-3 | `docs/reference/current-state.md:422`; `docs/reference/agent-evaluation.md:317,597`; `docs/limitations.md:305` | pass^1/pass^3 `NOT_MEASURED` | `README.md:229` reports targeted 30×3 `pass³ 27/30` | Distinguish: full frozen-test pass^k `NOT_MEASURED`; targeted 30×3 is a diagnostic subset and not a substitute. Under `69d3614` gate semantics, call it diagnostic, not PASS-equivalent |
| P1-4 | `README.md:3` (and `:22`) | "featuring multi-agent orchestration" / "Multi-Agent orchestration" | `docs/architecture.md:43-52`: routing-first; only bounded parallel fan-out and fixed supervisor-worker; not autonomous multi-agent planning | Reword to "routing-first orchestration with bounded fan-out / fixed supervisor-worker (not autonomous multi-agent)" |
| P1-5 | `docs/reference/memory-engineering-positioning-20261124.md:33-35` | Structured `TaskEpisode` handoff + checkpoint recovery is a "future proposal" | `docs/reference/current-state.md:227-235` documents an implemented read-only receipt projection (`runtime/task_episode.py`); full natural-language handoff remains future | Add a dated note: "As of 2026-12-05, a read-only TaskEpisode receipt projection exists; full handoff/reconciliation remains future. See current-state §TaskEpisode." Keep the original 2026-11-24 wording as the snapshot |
| P1-6 | `docs/production-readiness.md:3,156`, `SECURITY.md:31-33` | `PRODUCTION NOT_VERIFIED` boundary | Correct; Issue #100 still OPEN | Keep; use as the canonical boundary when fixing P0-7 and historical reports |
| P1-7 | `docs/reports/releases/fix-verification-report.md:194` | "项目达到生产就绪标准" | 2026-06-16 historical; contradicts current `PRODUCTION NOT_VERIFIED` | Add a `HISTORICAL SNAPSHOT (2026-06-16)` banner and explicitly exclude it from current readiness |
| P1-8 | `docs/reports/audit/README.md:1-5` | 2026-06-15 v5.2.2 audit index without inline banner | Historical snapshot | Add a dated/historical banner; do not let it override Current State |
| P1-9 | `docs/evaluation/final-20261203/DELIVERY-PLAN-20261203.md:3` | "未提交、未推送、未创建 PR" | The content is now in `main`/PR #106 | Mark as historical preparation draft; note it was subsequently delivered |
| P1-10 | `docs/audit/CODEX_REMEDIATION_PLAN.md:57` | P1-01 RAG pipeline unification still a defect | `docs/reference/current-state.md:553-556` + `test_p1_01` indicate closure | Add a closure note with the current evidence pointer |
| P1-11 | `docs/README.md:14`; `docs/reports/releases/changelog.md:5-7` | Next-release notes are unpublished draft / Unreleased ends at v1.2.1 | v1.3.0 released 2026-12-05 | Mark the draft superseded; add a v1.3.0 changelog section and `docs/reports/releases/v1.3.0.md` |

### P2 — clarity / hygiene

| # | File:line | Current claim | Recommended edit |
|---|---|---|---|
| P2-1 | `.env.example:63-67` | "默认全部关闭；可逐项回滚为 false" followed by `TOOL_RESULT_OPTIMIZATION_ENABLED=true` | Clarify layers: pure-Python fallback `false` (`core/config.py:702`); `.env.example`/Compose deploy default `true` (`deploy/compose/docker-compose.yml:250,442`) |
| P2-2 | PR #106 body (not repo doc) | `4463 passed / 234 skipped / 0 failed`, `301 human_confirmed` | Do not propagate. The external audit found local logs `4732/239/2 failed`, another `4734/239`, CI `4476/223`; no `4463` reproducible. If a doc needs a count, cite SHA-bound CI logs only |
| P2-3 | `docs/reports/releases/v1.3.0.md` | File missing | Create release notes from `gh release view v1.3.0`; link from README/changelog |
| P2-4 | `docs/architecture.md:326`, `docs/limitations.md:126,276` | "~70 metrics" | Keep as approximate but link the self-reporting `prometheus_exposition_metric_families` rather than a fixed count |

## 4. Safe to edit now vs must wait

### Safe to edit now (code/release facts, independent of eval provenance)

- P0-1 README release version → v1.3.0.
- P0-2/P0-3/P0-4/P1-1 SHA-role renames and snapshot labels (not the eval scores).
- P0-6 cache-fallback two-layer note **only if** it states the runtime wiring defect; do not claim `false` is effective.
- P0-8 metrics/DLQ update + ADR-009 superseding note.
- P1-4 multi-agent wording.
- P1-5 TaskEpisode snapshot note.
- P1-6/P1-7/P1-8/P1-9/P1-10 historical banners and closure notes.
- P1-11 v1.3.0 changelog/release notes.
- P2-1 `.env.example` layered-default comment; P2-3 missing release-notes file; P2-4 metric-count wording.

### Must wait for eval/provenance decision

- P0-5 all `301/301 human_confirmed` claims and `production-readiness.md:92`.
- P1-2 dataset count/SHA reconciliation (300 vs 301, `65d0792` vs `42083d18` vs `b1c683fd` vs `2a0fc08b`).
- P1-3 and all pass^k / formal-metric numbers.
- `README.md:16,18,180-240`, `current-state.md:15-47,184-188,370-423`, `agent-evaluation.md:9-18,315-374,586-597,646-662`, `limitations.md:25-44,301-305`, `CLEAN-SHA-RESULTS.md`, `EVIDENCE-INDEX.md` dataset rows.
- Any statement that `69d3614`/`2a0fc08b`/`unknown_provenance` is "current", until the commit is merged to `origin/main`.

## 5. Recommended wording anchors

- Release: `v1.3.0` = tag/merge `eb8daf261d52df907ef94d57e97e7b756ad94dff`, published 2026-12-05; `v1.2.1` = `7065afa…`, published 2026-12-02.
- Evaluation: formal real-model runs at `106dfa8…` (`git_dirty=false`), dataset `b1c683fd…`; delivery head `1868294…`; post-eval CI head `365987f…`.
- Provenance: as of local `69d3614`, 301/301 cases are `unknown_provenance` (dataset `2a0fc08b…`); formal human-confirmed metrics `NOT_MEASURED`; prior split numbers are diagnostic.
- Boundary: `PRODUCTION NOT_VERIFIED`; Issue #100 remains the only open external-acceptance issue; no real ERP write, enterprise TLS/catalog, staffed UAT or production capacity.
- Metrics: `/metrics` exposure and DLQ alert expression are VERIFIED_LOCAL; Alertmanager delivery and full-stack/Grafana rendering are `NOT_VERIFIED`.

## 6. Top 10 actions for this governance round (ordered)

1. Create `docs/reports/releases/v1.3.0.md`; update `README.md:314`, `docs/README.md:14`, `docs/reports/releases/changelog.md`.
2. Rewrite the SHA-role sections (`current-state.md:15-19,81-82`; `EVIDENCE-INDEX.md:13`) around the ledger in §1.1.
3. Replace all `301/301 human_confirmed` claims with the `unknown_provenance` / `NOT_MEASURED` statement, branch-scoped until `69d3614` is merged.
4. Reconcile the four dataset SHAs into one table and remove "current" ambiguity.
5. Scope `README.md:16` to 2026-12-05 clean-SHA reports; relabel frozen-50 `PASS` as historical prior-semantics.
6. Fix the cache-fallback document to state intended `false` vs effective runtime `true`; open/attach a code-wiring defect (`core/container.py:65` + `:838`) instead of silently documenting `false`.
7. Update `architecture.md:326` and ADR-009:88-91 for the verified `/metrics`/DLQ FIRING state, preserving Alertmanager `NOT_VERIFIED`.
8. Change `README.md:3` to routing-first + bounded fan-out/fixed supervisor-worker.
9. Add a dated TaskEpisode note to the 2026-11-24 Memory positioning doc.
10. Add historical banners to the June audit/release reports and June delivery/audit indexes; do not let them override Current State.

## 7. Read-only assurance

- No main documentation, source, test, config, git ref, PR or Issue was modified.
- The only write is this report under `docs/evaluation/final-governance-20261205/`.
- `git status` before writing showed only the pre-existing untracked `artifacts/final-governance-20261205/` and `docs/evaluation/final-governance-20261205/` directories.
- The audit script exit code is **0**; the conflicts above remain open because the script does not cover release/SHA/provenance/cache-default checks.
