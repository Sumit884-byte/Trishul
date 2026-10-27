# Trishul — Hackathon Submission Pack

Use this document as the source of truth while completing a hackathon
submission form. Replace bracketed values with the team's final information.

## Project title

Trishul

## Short description

Trishul is an evidence-driven AI code review agent that finds risks in real
repository changes, explains each one with rows from past reviews and the
MITRE CWE catalog, proposes fixes before a pull request is created, and
verifies the fix with real checks before reporting merge readiness.

## Problem and solution statement

Software teams often receive code-review comments after a change is already
packaged as a pull request. Reviewers must inspect a diff, understand its
repository context, identify security and logic risks, suggest tests, and then
trust that a proposed fix actually worked. AI-generated review comments can be
useful but are difficult to trust when they do not cite evidence or verify the
repair.

Trishul turns that process into an evidence-driven workflow. It reads a local
working tree, staged change, commit range, or GitHub pull request; coordinates
specialized review lenses for bugs, security, testing, performance, and
maintainability; and requires findings to point to concrete added lines. Each
finding then carries the Zetaris query that explains it and the rows it
returned: where the same weakness appeared in earlier reviews, joined with the
CWE entry it maps to. Before a pull request is opened, a developer can preview
a fix, approve it, verify it in an isolated workspace, rerun the review, and
compare the before-and-after results. Trishul reports READY TO MERGE, NEEDS
ATTENTION, or BLOCKED using verified findings, test evidence, and execution
status rather than an unsupported AI confidence score.

The same workflow is available through a React dashboard, CLI, GitHub Actions,
pre-push hook, and VS Code commands. This lets teams move review earlier in the
development cycle while keeping a human approval step before code is changed.

## Zetaris usage statement

Zetaris holds the evidence path. Two sources are registered in one Zetaris
instance: Trishul's past review findings (a Postgres JDBC datasource written by
the Trishul API after every review) and the MITRE CWE catalog (a Lightning REST
table over `cwe-api.mitre.org`). A saved SchemaStore view,
`trishul.finding_evidence`, joins them on the CWE id. For every finding,
Trishul sends one query to that view through the Zetaris REST API and returns
the SQL and the rows on the finding, where the review screen shows them beside
it. The setup SQL is in `infra/zetaris/`; the query code is in
`apps/api/trishul/evidence.py`. Credentials are read from environment
variables only.

## Meterless and NVIDIA Nemotron usage statement

With `TRISHUL_LLM_PROVIDER=meterless`, the model review runs through the local
Meterless runtime, an OpenAI-compatible endpoint at `http://127.0.0.1:8088/v1`.
Trishul reads the model list from `GET /v1/models`, so a review only claims a
model the runtime actually serves. Each request carries the runtime's proxy
token and the `meterless-app: trishul` and `meterless-scope: user` headers.
Nemotron mode routes the review to a Nemotron model from that list. The review
page shows the runtime state and the routing choice, and every review response
records the model id it ran on. The code is in `apps/api/trishul/meterless.py`;
all settings come from `.env`.

## Coding assistant usage statement

The team used AI coding assistants as repository-aware engineering partners
during the development of Trishul: to understand the architecture, review
implementation decisions, identify security and maintainability risks, suggest
missing regression tests, and improve project documentation. The
project-specific instructions in `.agents` were used to reason about
code-review quality and evidence-based findings. Task-session summaries and
screenshots are stored in `agent_sessions/`. Trishul's own deterministic review
checks, isolated verification workflow, and automated test suite remain
responsible for the final validation; assistant suggestions are not presented
as verified results until the project checks confirm them.

Update this statement so it exactly matches the tasks each teammate completed.

## Evidence-backed assistant usage snapshot

The repository includes three screenshot-backed sessions in
`agent_sessions/usage.json` and `agent_sessions/usage-report.md`. The supplied
screenshots show **1.483 displayed credits** across three sessions and three
repositories, from two accounts: `Sumit884-byte` and `sushh-05`. The evidence
shows a successful `arka` PR review, repository-URL routing investigation for
`techfocus`, and a blocked `barrier2action` review with 104 findings. It does
not show the assistant fixing findings, so the recorded resolved count is
**0**.

## Technology and category tags

- Python, FastAPI, Pydantic
- React, Vite, JavaScript
- Zetaris Lightning, Postgres, MITRE CWE API
- Meterless runtime, NVIDIA Nemotron
- Git, GitHub Actions, GitHub CLI
- AI-assisted developer tools
- Code review, testing, security, developer productivity

## Demo checklist

- [ ] Public repository URL added to the submission.
- [ ] Deployed application URL opens without local setup.
- [ ] Vercel deployment passes `GET /api/health`.
- [ ] Demo starts with a real change or planted bug.
- [ ] Review findings cite changed lines.
- [ ] An expanded finding shows the Zetaris SQL and the returned rows.
- [ ] The review header shows the Meterless model id in Nemotron mode.
- [ ] Fix preview and human approval are shown.
- [ ] Verification and re-review are shown.
- [ ] Final readiness result is shown.
- [ ] Sponsor technology usage is explained on screen.
- [ ] Video length and format match the event rules.
- [ ] Cover image and slide deck uploaded.
- [ ] No secrets, `.env` files, virtual environments, or dependency folders are committed.
