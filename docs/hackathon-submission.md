# Trishul — IBM Bob 2.0 Hackathon Submission Pack

Use this document as the source of truth while completing the lablab.ai
submission form. Replace bracketed values with the team's final information.

## Project title

Trishul

## Short description

Trishul is an evidence-driven AI code review agent that finds risks in real
repository changes, proposes fixes before a pull request is created, and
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
maintainability; and requires findings to point to concrete added lines. Before
a pull request is opened, a developer can preview a fix, approve it, verify it
in an isolated workspace, rerun the review, and compare the before-and-after
results. Trishul reports READY TO MERGE, NEEDS ATTENTION, or BLOCKED using
verified findings, test evidence, and execution status rather than an
unsupported AI confidence score.

The same workflow is available through a React dashboard, CLI, GitHub Actions,
pre-push hook, and VS Code commands. This lets teams move review earlier in the
development cycle while keeping a human approval step before code is changed.

## IBM Bob usage statement

IBM Bob 2.0 was used by the team as a repository-aware engineering partner
during the development of Trishul. Bob was used to understand the architecture,
review implementation decisions, identify security and maintainability risks,
suggest missing regression tests, and improve project documentation. The team
also used Bob with the project-specific instructions in `.bob` to reason about
code-review quality and evidence-based findings. Bob task-session summaries and
screenshots are stored in `bob_sessions/`, while the resulting repository
analysis is documented in `docs/`. Trishul's own deterministic review checks,
isolated verification workflow, and automated test suite remain responsible for
the final validation; Bob's suggestions are not presented as verified results
until the project checks confirm them.

Update this statement so it exactly matches the tasks your teammate completed.

## Evidence-backed Bob usage snapshot

The repository includes three screenshot-backed Bob sessions in
`bob_sessions/usage.json` and `bob_sessions/usage-report.md`. The supplied
screenshots show **1.483 displayed Bobcoins** across three sessions and three
repositories. They visibly identify two accounts: `Sumit884-byte` and
`sushh-05`. The evidence shows a successful `arka` PR review, repository-URL
routing investigation for `techfocus`, and a blocked `barrier2action` review
with 104 findings. It does not show Bob fixing findings, so the recorded
resolved count is **0**. Complete `bob_sessions/TEAM_MEMBER_MAPPING.md` with
the third teammate's real identity, screenshot, and usage before submission.

## Technology and category tags

- Python, FastAPI, Pydantic
- React, Vite, JavaScript
- Git, GitHub Actions, GitHub CLI
- IBM Bob 2.0
- AI-assisted developer tools
- Code review, testing, security, developer productivity

## Demo checklist

- [ ] Public repository URL added to the submission.
- [ ] Deployed application URL opens without local setup.
- [ ] Vercel deployment passes `GET /api/health`.
- [ ] Demo starts with a real change or planted bug.
- [ ] Review findings cite changed lines.
- [ ] Fix preview and human approval are shown.
- [ ] Verification and re-review are shown.
- [ ] Final readiness result is shown.
- [ ] IBM Bob usage is explained on screen.
- [ ] Video is MP4, no longer than three minutes, with at least 90 seconds of the product in action.
- [ ] Cover image and slide deck uploaded.
- [ ] Bob screenshots from each participating team member are committed.
- [ ] No secrets, `.env` files, virtual environments, or dependency folders are committed.
