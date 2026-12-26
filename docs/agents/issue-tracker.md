# Issue Tracker (Local Markdown)

This repository uses local markdown files under `.scratch/` for Matt Pocock workflow planning and ticket execution. `.scratch/` is gitignored so temporary working specs, tickets, and spikes stay out of the public repository.

## Paths

- Spec: `.scratch/<feature>/spec.md`
- Tickets: `.scratch/<feature>/issues/<NN>-<slug>.md` (zero-padded two-digit sequence, e.g., `01-boundary-and-baseline-check.md`)
- Spikes: `.scratch/spikes/<H-id>/` (throwaway probes only; never merged into `src/` or tracked)

## Ticket Format

Each ticket is a vertical slice that is independently verifiable and lists:

- `**What to build:**` one-sentence deliverable
- `**Blocked by:**` upstream ticket numbers (or `None`); dependency graph must be acyclic
- `**Status:**` `ready-for-agent` | `in-progress` | `blocked` | `done`
- Acceptance checklist (`- [ ]` items, each paired with a concrete verification command or artifact)

## Execution Rules

1. Read this file, `docs/agents/domain.md`, the spec, and all ticket statuses before starting a ticket.
2. Execute **one ticket per fresh subagent session** (`opencode run`).
3. Verify acceptance criteria with real command output before updating `Status: done` and committing with the ticket reference (e.g., `[T01]`).
4. Run `code-review` in a fresh, history-free context against `git diff` and the spec (Standards and Spec axes reported separately).
