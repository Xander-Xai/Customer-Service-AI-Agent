# Security Policy

## Scope

This repository is an independently maintained engineering reference
implementation. It is not a production service and does not contain real
customer, order, ERP, credential or enterprise directory data. Security reports
should concern the code and its documented boundaries in this repository.

## Reporting a vulnerability

Please **do not** open a public issue for a suspected vulnerability. Use GitHub's
private vulnerability reporting for this repository
([`Security` → `Report a vulnerability`](https://github.com/Xander-Xai/Customer-Service-AI-Agent/security/advisories/new)).
This is the single canonical disclosure channel; there is no dedicated security
email address or third-party portal. Include:

- affected commit/tag and file(s),
- reproduction steps and expected vs. actual behavior,
- whether the issue requires a real provider, ERP or production environment,
- any evidence that stays within the synthetic/public boundary.

Do not include real customer data, production credentials, private keys or
internal business documents in a report.

Response is **best-effort** (single-maintainer engineering reference project
without a paid on-call rotation or contractual SLA). Public Issues are welcome
for ordinary bug reports, documentation fixes and feature discussion that do not
contain vulnerability details.

## Supported versions

Security fixes target the latest `main` and the latest tagged release. Historical
tags are engineering-reference snapshots and may not receive backports.

## Security boundaries

- `PRODUCTION NOT_VERIFIED`: real ERP writes, enterprise directory/TLS, staffed
  agent UAT and multi-replica capacity are external acceptance items tracked in
  Issue #100.
- Tool/MCP/A2A results are not authorization. High-risk actions require the HITL
  approval path, and approval does not mean the external action succeeded.
- Delivery is at-least-once. Local CAS/ledger and deterministic staging tools do
  not establish end-to-end exactly-once semantics for an external ERP.
- Credentials for real-provider evaluation live only in the git-ignored
  `secrets/provider.env`; `.env`/`.env.test` must keep placeholder values.
- See [docs/design/security.md](docs/design/security.md),
  [docs/limitations.md](docs/limitations.md) and
  [DATA_PROVENANCE.md](DATA_PROVENANCE.md) for the detailed boundaries.

## License

Security reports and fixes are handled under the repository's
[Apache-2.0](LICENSE) terms.
