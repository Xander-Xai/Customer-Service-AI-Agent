# Repository instructions

## Reporting current project status

1. Read the live repository metadata for the default branch (currently `main`). Resolve its remote head SHA, then read the README, [implementation reference](docs/reference/current-state.md), relevant source, tests and [evidence](docs/production-readiness.md) at that exact SHA. Report the branch, SHA and check time. A local checkout may lag the remote.
2. Read current PR and Issue metadata from GitHub when reporting their state. Use the PR's actual base, draft flag and merged status. Verify that a claimed merge is present in the default branch before counting it as delivered. Use PR bodies, archived reports and conversation notes for historical context.
3. Check Actions for the exact SHA, and state what ran, passed, failed, was skipped or is pending. Report release/tag and deployment evidence separately. When a source is unavailable, say which claim could not be verified.
4. State the environment and dataset behind each finding. Distinguish implemented code, test evidence, measured results and production validation. Keep public-repository evidence separate from personal or employment history.
5. When changing a feature or interface, update its current documentation and existing generated contracts in the same PR. Keep dated audits labelled with the snapshot date.

## Project history and Memory engineering
- This customer service Agent and Beauty-Industry-RAG-QA-System belong to the SAME earlier employer/employment phase. Gaobao-Advisor is a later employer's project. Never combine their dates, performance metrics, delivery claims, or PR progress.
- Current November 2026 governance patches are not retroactive proof of previous employment-time deployment. Verify actual main-branch code, CI, runtime results and production evidence.
- The main Memory advantage here is **episode/run state**: LangGraph checkpoint + durable AgentRun + authorized tool-call receipt + approval/HITL + idempotency. These records are more authoritative for resume/replay than an LLM summary, and must never be overwritten by one.
- `EnhancedSessionManager` recent-history and summary are only conversational context. Summaries/user history MUST NOT become system instructions, order facts, approvals, or tool execution evidence. Preserve provenance of results, business identifiers, task/run ID and verified next step separately.
- On restart or checkpoint restoration: never infer that a side-effect tool has run or not run solely from summary text; inspect the run ledger and durable receipts, then retry only if the operation ID is idempotent and authorized.
- Test user-authored prompt injections in older sessions, failed summary handling, session erasure, checkpoint restart, replay and duplicate side effects. Do not copy user preference stores or Pi/OpenCode branch summaries wholesale into customer-order state.
- Read `docs/reference/memory-engineering-positioning-20261124.md` and existing `docs/reference/current-state.md` before modifying Runtime or Memory.

## Architecture change gate
- Follow [architecture decision freeze](docs/architecture.md#architecture-decision-freeze--2026-11-25). No new autonomous role, framework or remote boundary without a concrete business need, simpler baseline, failure contract and regression evidence. ResponseAgent is a deterministic postprocessor; never claim ERP exactly-once from local CAS/ledger. Separate architecture simplification from capability-gap work.

- Response text cache must not short-circuit durable work or replace tool/approval receipts. Keep response cache eligibility shared by the actual graph read and normal finalization write; fallback finalization must not cache. Do not claim semantic matching safety without independent evaluation.

## Change and acceptance workflow
- Keep changes scoped to this repository. Do not edit sibling portfolio projects or rewrite user-owned worktrees.
- Classify verification by impact: **L0** documentation/config wording (link and consistency checks); **L1** isolated logic (targeted unit tests + lint); **L2** service/database/API integration (relevant integration tests and contract checks); **L3** Runtime, security, concurrency, persistence, protocol, or deployment changes (real dependency tests/fault cases and required full CI). A lower level does not substitute for a higher one when the changed boundary requires it.
- For a PR, verify exact base/head, draft state, review state and all required checks. Do not merge while a required check is failed, skipped without justification, or pending. Main-branch presence and post-merge CI are separate evidence.
- Close an Issue only when its stated acceptance criteria are met. For external acceptance blockers, record completed code/tests, remaining environment/owner prerequisites and objective pass criteria; do not replace real ERP, staff UAT, human labels or production validation with fixtures.
- Delete a local or remote branch only after checking PR linkage, worktree use, merge/squash equivalence, unique commits and uncommitted content. Preserve unclear or unique work for review.
- Report CI, published releases/images and deployments separately. No release or production deployment without explicit authorization and the documented release gates.

Contribution and risk-level test procedures are in [`CONTRIBUTING.md`](CONTRIBUTING.md).

## Evaluation and CI operating rules (2026-12-02)

- CI separates three-version functional tests from coverage: `test (3.10/3.11/3.12)`
  run unit/security/integration/e2e/stress without coverage; the `coverage` job
  uses the verified 3.10 toolchain, collects with `coverage run`, and generates
  reports in a bounded 3-minute step. Do not re-merge coverage into the matrix.
- Before any real-provider eval:
  1. `make eval-preflight ARGS="--profile <profile> --i-authorize-external-calls"`
     (set `AGENT_EVAL_REAL_PROVIDER_AUTHORIZED=1`; set `LLM_HTTPX_TRUST_ENV=true`
     when a local proxy is required).
  2. `make eval-smoke ARGS="--profile <profile>"` (5 representative cases).
  3. Only then run the frozen manifest:
     `make eval-agent-v2 ARGS="--split frozen_test --profile <profile> --i-authorize-external-calls"`.
- Formal frozen selection is the 50 human-reviewed ids in
  `docs/evaluation/agent-eval-v2-phase1-review-60.csv`. Never substitute a JSONL
  prefix or a smaller `--max-cases`.
- Each trial is appended to `<report>.partial.jsonl`; `--resume` refuses to mix
  a different code/data/manifest/model/provider fingerprint.
- MCP under Celery must use the source-level stderr fix already in `tools/mcp_adapter.py`
  and `tests/unit/test_mcp_sdk_client.py`; do not hot-patch running containers.
- If preflight reports 401/403, proxy failure, model/base-URL mismatch or an empty
  chat channel, stop and fix the environment before spending more eval calls.

## Public repository and private-career boundary (mandatory)

This section governs every publication surface owned by this repository: tracked and untracked files, staged diffs, generated documentation, commits, branches, tags, releases, pull-request titles/bodies/comments/reviews, Issues and attachments, CI logs/artifacts, packages, container images, screenshots, and documentation sites.

### Content classification

Classify every new or changed artifact before it is committed or published:

- **PUBLIC_ENGINEERING** — source code, architecture and API contracts, reproducible engineering procedures, clearly synthetic fixtures, and factual test/evaluation evidence whose data, model, code SHA, environment, denominator, limitations, and redistribution rights are stated.
- **PRIVATE_CAREER** — CV/resume, cover letters, job applications, target-role/JD analysis, salary or recruiter information, interview question banks and answers, oral scripts, personal project narratives, personal contribution/experience claims, job-search strategy, and private career-planning records. These do not belong in a public engineering repository.
- **RESTRICTED_CONFIDENTIAL** — employer/customer internal documents, non-public conversations or records, personal data, credentials, secrets, proprietary source data, licensed material without redistribution rights, and any data whose publication permission is not established. These must not be committed.
- **MIXED** — an artifact containing both public engineering facts and private-career or restricted material. Split it into separate artifacts; retain only independently supportable, redistributable engineering facts in public.

### Mandatory publication rules

1. The default publication scope is **PUBLIC_ENGINEERING only**. Never place PRIVATE_CAREER, RESTRICTED_CONFIDENTIAL, or unsplit MIXED content in this repository.
2. Do not create, copy, regenerate, rename, or link private career artifacts here. Do not expose the name, URL, filesystem path, branch, or file listing of a private career workspace in public files, PRs, Issues, logs, or release notes.
3. Do not infer personal authorship, employment, job title, employer deployment, ownership, or individual contribution from repository presence. Publish personal attribution only when the Owner explicitly approves the exact wording and supporting evidence; do not imply that current public maintenance proves historical employment-time delivery.
4. Preserve negative results, denominators, provenance, code/data/model fingerprints, and limitations. Never rewrite or selectively omit engineering evidence to improve a resume, interview narrative, or public impression.
5. Synthetic, licensed, public-source, and production data/results must remain clearly distinguished. A public URL does not by itself establish redistribution rights.
6. Before commit, push, PR creation/update, release, or artifact publication, inspect the complete staged diff and all generated outputs and PR/release metadata. Run existing repository secret, license, redistribution, and public-boundary checks where available; also perform a human content-classification review because automated secret scanners do not detect private career narratives. If any changed artifact is PRIVATE_CAREER, RESTRICTED_CONFIDENTIAL, or unresolved MIXED, stop publication and split or relocate it first.
7. Record the gate as **PASS**, **BLOCKED_PRIVATE_CAREER**, **BLOCKED_CONFIDENTIAL_OR_UNLICENSED**, **BLOCKED_MIXED_CONTENT**, or **UNKNOWN**. Do not report PASS when a required scan or manual review was skipped.
8. If a task explicitly requires interview or career material, create it in an Owner-approved private workspace. If the private destination is unknown, ask before creating or copying the artifact. A public repository is not a fallback destination.

### Historical exposure and remediation

Deleting a file in a new commit does not remove it from prior commits, tags, releases, pull-request diffs, caches, mirrors, or other clones. Treat discovered pre-existing exposure as **HISTORICAL_EXPOSURE**: inventory the exact paths, refs, PRs, releases, and affected content; preserve the source and its hashes; and propose a separate remediation plan. Do not silently delete source material, rewrite public history, force-push, delete tags/PRs, or request cache purges. Each such action requires separate explicit Owner authorization, an impact analysis, and a rollback/recovery plan. Do not claim external copies have been erased when they cannot be verified.

### Documentation ownership

Keep this `AGENTS.md` section as the canonical instruction for coding agents. Put product-level publication scope in an existing authoritative `SPEC.md` when one exists; do not create a duplicate specification solely to repeat these rules. Keep README navigation concise and do not create parallel governance ledgers or scanners without an evidenced need.

### Customer-service data boundary

For this repository, never publish actual customer conversations, names or identifiers, order/ticket records, CRM/ERP exports, employee/agent records, internal support playbooks, private provider/tool traces, production credentials, or employer-only documents. Examples and tests must use clearly synthetic or explicitly redistributable data. A scrubbed transcript is not automatically safe: check re-identification risk and contractual rights.

For this repository, run `python scripts/check_public_repository_boundary.py` and `python -m pytest tests/unit/test_public_repository_boundary.py -q` as part of the publication gate. Use `--history` only for an explicit historical-exposure audit; its documented retired-file baseline is not a clean-working-tree result.

## Agent skills

Local markdown workflow configuration lives in [`docs/agents/`](docs/agents/):

- [`docs/agents/issue-tracker.md`](docs/agents/issue-tracker.md): spec and ticket locations, status conventions, and dependency rules.
- [`docs/agents/domain.md`](docs/agents/domain.md): required domain reading order (`docs/reference/glossary.md`, ADRs, current state, memory positioning, and public-repository boundary).

## 流程硬门禁与异常处理规则

- 变更回流：实现中发现 spec/ADR/数据模型有误，禁止直接改代码跳过；先提出变更点（改什么、影响哪几张票、验收怎么变），经用户确认并回写 spec/ADR 及受影响票后，再改代码。
- TDD 防作弊：先展示失败测试输出，红灯确认后先 `git add tests/` 暂存；绿灯写完 `git diff tests/` 必须为空。未经批准禁止修改或削弱测试断言、禁止硬编码绕过真实逻辑。
- 3 次熔断：同一错误连续修复 3 轮未通过，停机汇报已试方案、根因判断、需拍板的选项。
- Spike 隔离：假设验证脚本放 `.scratch/spikes/`（已写入 `.gitignore`），不走 TDD、不污染正式代码，只回写实测结论。
- 独立评审：`code-review` 用全新无历史上下文，仅对照 `git diff` 与 spec 核验 Standards / Spec 两轴。
- 逃生舱：改动少于 3 个文件且不改接口/数据模型的 bugfix，直接复现测试→修复→全量测试，不走完整流程。
- 开发期安全：只用脱敏 Fixture 与受限测试 Key，禁止打印环境变量、接触生产数据。
- 单票封顶：单票超约 45 分钟未收尾，停工拆票。
- 教练规矩：每次开工先读 `docs/agents/`、spec 与票状态再汇报下一步，不凭聊天记忆猜进度；一次只推进一张票，扩 scope 前先确认；汇报完成必须附证据，没证据写 `NOT_RUN`。
- 公开边界：遵循上方 `Public repository and private-career boundary (mandatory)` 权威规则及 `python3 scripts/check_public_repository_boundary.py` 门禁。
