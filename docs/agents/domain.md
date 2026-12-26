# Domain Reading & Boundary Conventions

Before planning, implementing, or reviewing any ticket, read these sources in order:

1. [`docs/reference/glossary.md`](../reference/glossary.md) — canonical one-line definitions of repository terms.
2. [`docs/decisions/README.md`](../decisions/README.md) — adopted ADRs (and any superseded records).
3. [`docs/reference/current-state.md`](../reference/current-state.md) — current main-branch runtime facts, evaluation provenance, and open limitations.
4. [`docs/architecture.md`](../architecture.md#architecture-decision-freeze--2026-11-25) — architecture decision freeze (no unapproved new autonomous role, framework, or remote boundary).
5. [`docs/reference/memory-engineering-positioning-20261124.md`](../reference/memory-engineering-positioning-20261124.md) — required reading before touching Runtime or Memory.
6. [`DATA_PROVENANCE.md`](../../DATA_PROVENANCE.md) — public-repository boundary rules; keep tracked files strictly `PUBLIC_ENGINEERING` and verify with `python3 scripts/check_public_repository_boundary.py`.

## Evidence & Attribution Rules

- Separate implemented code, local/CI test evidence, measured results, and production validation (`PRODUCTION NOT_VERIFIED`).
- Unmeasured items must be marked `NOT_RUN` / `NOT_MEASURED` / `NOT_VERIFIED` — never fabricate numbers.
- Do not mix metrics or code claims from unmerged branches (e.g., `governance/bplus-g04-r1-reliability`) into `main` documentation.
- Do not place private career/job-seeking documents into tracked files of this public repository.
