# Branch / PR / issue inventory (2026-12-02)

Snapshot: `main` = `34b6324eca88bc9b00b5665437e54035f237eeb8`
(`v1.2.0`), checked against the live GitHub repository at 2026-12-02 13:34 UTC+8.

| Item | Count | Disposition |
|---|---|---|
| Open pull requests | 0 | Nothing to merge, close or rebase |
| Open issues | 1 | [#100](https://github.com/Xander-Xai/Customer-Service-AI-Agent/issues/100) — external production acceptance only; keep open |
| Local branches | 69 | 1 is `main`; the other 68 have commits not in `main` |
| Branches safely merged into `main` | 1 (`main` itself) | No `-d` candidates |
| Worktrees | 4 | `main` plus three unique-work branches (below) |

## Closed PRs with unmerged heads

| PR | Head | Disposition |
|---|---|---|
| #93 | `ee649dc` (`feat/memory-resource-governance-20261127`) | Draft, stale base, required `security` skipped. Substantive pieces ported to main in #99 (`5e349ef`). Worktree kept as unique archive. |
| #95 | `0e56e2b` (`refactor/arch-convergence-20261130`) | Functional lanes passed, 3.12 coverage stalled twice; closed as deferred under the architecture decision freeze. Critical terminal-state fix ported in #98. Branch kept for reference. |

## Active worktrees (kept, not deleted)

| Worktree | Branch | Status |
|---|---|---|
| `/home/dev/projects/csa-agent-eval-v2` | `feat/agent-eval-v2-acceptance` | Unique eval work; not merged |
| `/home/dev/projects/customer-service-ai-agent-issue86` | `feat/issue-86-mcp-a2a-defaults` | Unique protocol-defaults work; not merged |
| `.worktrees/memory-resource-governance-20261127` | `feat/memory-resource-governance-20261127` | #93 head; partially ported, rest unique |

## Cleanup decision

No local branch qualifies for safe deletion: `git for-each-ref --merged=main`
returns only `main`, and every other branch carries unique commits. The three
non-main worktrees are checked out on those branches and are not dirty, but
their work has not been fully incorporated. Deleting them would lose the only
copy of unique work. Therefore **no branch or worktree was deleted** in this
closeout. If deletion is still wanted, it requires a separate reviewed pass
with explicit confirmation after the unique commits are either ported or
archived.

## Addendum — verified archive and scoped cleanup (same day)

Live metadata at the later check supersedes the snapshot above: PR **#102 is
MERGED** (squash `f7a77c1ad30a0a6649b8fd2d09d8ae1dd04288dd`) and remote `main`
is `f7a77c1`, while the local checkout was still at `34b6324`. There are **zero
open PRs**; Issue **#100 remains OPEN** and was not touched. #93/#95 were not
reopened — their substantive fixes remain delivered through #99/#98.

All 69 non-main branches were audited by patch-id (`git cherry -v main`),
worktree/dirty state and PR linkage; 67 bundles and 2 worktree
uncommitted-content sets were written under
`~/.evidence-archive/customer-service-ai-agent/2026-12-02/branches/` and verified
with `git bundle verify` plus exact tip matching. Six content-equivalent
branches with no worktree and no open PR were then deleted:
`docs/clarify-main-sha`, `docs/final-evidence-status-20261126`,
`docs/v1.1.0-release-notes`, `fix/runtime-chaos-code-provenance`,
`governance/project-closeout-20261126`, `test/side-effect-receipt-crash-window`.
Each is tree-identical to a squash already in main (respectively `e19833e`,
`fb52d9c`, `ce418cb`, `5191e81`, `57a15e4`, `31a11f9`).

Preserved deliberately: the 60 branches with net unique content (including the
`preserve/*` WIP set and `feat/memory-resource-governance-20261127`, whose PR
#93 closed without merge); `feat/agent-eval-v2-acceptance` and
`feat/issue-86-mcp-a2a-defaults`, which are checked out in sibling/user-owned
worktrees and are not rewritten here; and `docs/demo-closeout-20261202`, whose
sibling worktree has an untracked file (archived, not modified). Full table:
`~/.evidence-archive/customer-service-ai-agent/2026-12-02/branches/branch-archive-report.md`.
