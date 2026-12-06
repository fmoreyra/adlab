# Agent notes — AdLab Laboratory System

Conventions for AI agents and humans working in this repo. Coding style and Django rules also live in `.cursorrules` and `CLAUDE.md`.

## Feature documentation

Non-trivial features must be documented across the **project docs structure**, not only as a CHANGELOG bullet.

Canonical rule (always applied in Cursor): [`.cursor/rules/feature-documentation.mdc`](.cursor/rules/feature-documentation.mdc).

### Quick map

| Concern | Where |
|---------|--------|
| Living step status (01–19+) | `docs/internal/IMPLEMENTATION_STATUS.md` |
| Historical step plans | `docs/internal/archive/planning/main-project-docs/steps/` |
| Major feature write-ups | `docs/internal/*.md` (e.g. `PROTOCOL_BILLING.md`, `REPORT_WORKFLOW_AND_SIGNATURE.md`) |
| Smaller ops notes | `docs/internal/operations/` |
| User guides (Spanish) | `docs/user-guides/`, `docs/workflows/`, `docs/troubleshooting/` |
| Internal index | `docs/internal/index.md` |

### Example

«Facturar a» (`ProtocolBilling`) spans Steps **03** (protocol), **06** (report HTML/PDF), and a **07** follow-up (OT prefill). Doc hub: [`docs/internal/PROTOCOL_BILLING.md`](docs/internal/PROTOCOL_BILLING.md).

## Commands

Prefer `make test-with-sqlite`, `make manage ARGS="..."`, `make lint` / `make format`. See `CLAUDE.md`.
