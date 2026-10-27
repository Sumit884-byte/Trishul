# Trishul

Trishul is an AI-powered, repository-aware code review agent. It reviews a local git diff or a GitHub pull request, writes a walkthrough and pre-merge checklist, and shows findings in a small web UI. A review stays in the terminal, the page, or chat. Trishul posts on the pull request only when you pass `--publish`.

## Architecture

```text
Browser -> FastAPI /api/reviews -> ReviewOrchestrator
                              -> RepositoryAnalyzer
                              -> DiffParser
                              -> Bug, Security, Test, Performance, Maintainability agents
                              -> Finding verification
```

`TRISHUL_LLM_PROVIDER=mock` runs those deterministic checkers against added lines. `TRISHUL_LLM_PROVIDER=openai` sends the diff to an OpenAI-compatible chat API when `OPENAI_API_KEY` is set. Every finding must cite an added line; verification drops anything else. One agent failure leaves the other findings in place and marks the review `partial`.

## Setup

Requires Python 3.11+.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn apps.api.trishul.main:app --reload
```

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m uvicorn apps.api.trishul.main:app --reload
```

Open http://127.0.0.1:8000. The API docs are available at http://127.0.0.1:8000/docs.

### React frontend

The review workspace is a Vite-powered React app. Run the API and frontend in separate terminals:

```powershell
python -m uvicorn apps.api.trishul.main:app --reload
cd apps/web
npm.cmd install
npm.cmd run dev
```

Open http://127.0.0.1:5173 during development. The Vite server proxies `/api` to FastAPI. For a single-server preview, run `npm.cmd run build` in `apps/web`; FastAPI serves `apps/web/dist` when that build exists.

### CLI review

Run a review directly from the repository you are already working in. No upload or website is required:

```powershell
python -m apps.api.trishul.cli review
python -m apps.api.trishul.cli review --diff staged
python -m apps.api.trishul.cli review --range main...HEAD
python -m apps.api.trishul.cli review --pr https://github.com/owner/repo/pull/42
```

That command prints a summary: file counts, readiness, and how many findings are high, medium, and low. Pass `--detail` to print each finding. Pass `--publish` to post the agent reviews on the pull request. Without `--publish`, Trishul does not comment.

Use `--json` for CI or scripts and `--proof` to write a shareable Markdown report:

```powershell
python -m apps.api.trishul.cli review --json
python -m apps.api.trishul.cli review --proof .trishul/review-proof.md
```

The command exits with `0` when the review is ready to merge, `1` when attention is needed, and `2` when the review could not run. This makes it suitable for pre-commit, pre-push, and CI workflows.

### GitHub Actions

The repository includes `.github/workflows/trishul-review.yml`. Copy that workflow into the repository that receives pull requests. It runs there when a pull request targets that repository. The head branch can be in the same repository or in a fork. The job fetches `refs/pull/<number>/head`, which GitHub keeps on the target repository for both cases, and reviews that head against the base commit. It uses the deterministic mock provider by default, adds the review output to the Actions job summary, uploads a Markdown proof report, and fails the check when the review is not ready to merge. The workflow does not run for a pull request opened against a different repository.

The workflow does not require an API key. For an OpenAI-backed workflow, replace `TRISHUL_LLM_PROVIDER: mock` with `openai` and configure `OPENAI_API_KEY` as a repository secret. Do not expose secrets to untrusted fork pull requests.

### Pre-push review hook

Enable the versioned hook once per clone:

```powershell
git config core.hooksPath .githooks
```

After that, normal `git push` runs Trishul against the commits being pushed and stops when the review needs attention. To intentionally bypass it for an emergency push, use `git push --no-verify`.

The GitHub Actions workflow writes the summary to the job log and uploads the proof report. It does not comment on the pull request.

### VS Code extension

The development extension in `extensions/trishul-vscode` adds these Command Palette actions:

```text
Trishul: Review Working Tree
Trishul: Review Staged Changes
Trishul: Review Branch Range
```

Press `F5` while working from the extension folder to launch it. The commands run the same CLI and show results in a `Trishul` output channel. Set `trishul.pythonCommand` when the project uses a custom Python executable.

### Deploy a public demo on Vercel

The repository includes `vercel.json` and `api/index.py` for a Vercel deployment. Vercel builds the React app from `apps/web` and exposes the FastAPI application as a Python Function. The default deployment uses the deterministic `mock` provider, so it does not require an API key.

Deploy from the repository root with the Vercel CLI:

```powershell
npm.cmd install --global vercel
vercel login
vercel
vercel --prod
```

The deployed API health check is `/api/health`. GitHub pull-request reviews work when the deployment has the required public-repository access. Local filesystem review and persistent fix workspaces remain local-development features because Vercel Functions are ephemeral; use a persistent backend for those workflows in a production deployment.

See `docs/hackathon-submission.md` for the submission checklist and `agent_sessions/README.md` for the coding-assistant evidence structure.

## Environment

Copy `.env.example` to `.env`. No API key is needed for the mock reviewer.

`TRISHUL_ALLOWED_ROOT` confines `repository_path` to that directory. The response omits the raw patch and caps the file list at `TRISHUL_MAX_CONTEXT_FILES`. Set `TRISHUL_API_TOKEN` to require `Authorization: Bearer` on review and fix-session endpoints. The page can review the working tree, the index, or a commit range.

Enter a pull request URL, `owner/repo#123`, or a number. Trishul reviews that pull request diff and keeps the result local. A number uses `TRISHUL_GITHUB_REPO` or the `origin` remote. Posting uses the GitHub CLI (`gh auth login`) and happens only with `--publish` or `publish: true` on the review API.

`.trishul.yml` sets `profile` to `chill` (high severity only), `balanced` (low-severity notes stay in the walkthrough), or `assertive` (nits are inline comments). `ignore` adds path globs on top of the default lockfile and generated-file skips.

Before opening a pull request, run the local review and create a fix session for a high-confidence finding. Approve verification explicitly; Trishul creates a persistent isolated workspace, detects available project checks, verifies the patch, re-runs review, and compares findings. Only an explicit apply action can modify the working tree.

Verification now records both isolated states: checks run before the proposed fix and checks run after the fix is reapplied. PASS and NOT RUN are reported separately; Trishul does not invent regression evidence when a repository has no runnable checks.

Every review also produces an evidence-based merge-readiness decision: READY TO MERGE, NEEDS ATTENTION, or BLOCKED. The score is calculated from verified finding severity, test gaps, dropped findings, and review execution errors; it is not an LLM-generated confidence number.

## Zetaris evidence

Each finding can carry the rows that explain it. Trishul writes every reported finding to a Postgres table, and Zetaris joins that history with the MITRE CWE catalog. On the review screen, an expanded finding shows the SQL Trishul sent to Zetaris and the rows Zetaris returned: earlier reviews that hit the same weakness, with the CWE name and exploit likelihood.

| Piece | Where |
|---|---|
| Source 1: past review findings | `infra/zetaris/history/01_review_findings.sql`, Postgres JDBC datasource `TRISHUL_HISTORY` |
| Source 2: MITRE CWE catalog | `infra/zetaris/setup/02_cwe.sql`, Lightning REST table over `cwe-api.mitre.org` |
| Saved join | `infra/zetaris/setup/03_finding_evidence.sql`, view `trishul.finding_evidence` |
| Query per finding | `apps/api/trishul/evidence.py` |

Setup, with a running Zetaris instance:

```bash
# 1. Start the history database on the Zetaris Docker network.
TRISHUL_HISTORY_PASSWORD=<choose one> docker compose -f infra/zetaris/docker-compose.yml up -d

# 2. Put the Zetaris and history settings in .env (see .env.example), then
#    register both sources and save the join.
python scripts/zetaris_setup.py

# 3. Review a change so the history has rows (the demo repository's README
#    stages one), then count each source and the join.
python -m apps.api.trishul.cli review --repo examples/trishul-demo-repo --diff staged
python scripts/zetaris_setup.py --check
```

Finding evidence is off until `ZETARIS_REST_URL` is set with either `ZETARIS_API_KEY` or `ZETARIS_USERNAME` and `ZETARIS_PASSWORD`. With a username and password, Trishul signs in through `GET /auth/login` and sends the returned `idToken` as the bearer token, signing in again once if it expires. On the local Docker install, the REST API is published on host port 8768, so `ZETARIS_REST_URL=http://127.0.0.1:8768/api/v1.0`. History is recorded only when `TRISHUL_HISTORY_DSN` is set and `psycopg` is installed. A failed Zetaris query is reported on the finding and in the review errors; it never changes the merge-readiness score. `POST /api/evidence` runs the query for a single finding, and `GET /api/evidence/status` reports what is configured.

## Meterless runtime

Set the model provider to Meterless in `.env`, and reviews send the diff to the local Meterless runtime. The deterministic checks still run beside it.

```bash
TRISHUL_LLM_PROVIDER=meterless
METERLESS_MODE=nemotron                    # or auto
# Optional. Unset, Trishul Auto Detects the runtime and reads its proxy-token file.
# METERLESS_BASE_URL=http://127.0.0.1:8088
# METERLESS_TOKEN=<runtime proxy token>    # or METERLESS_TOKEN_FILE=<path>
```

This follows the Meterless Runtime 0.90.0 provider contract.

| Setting | Default | Notes |
|---|---|---|
| `METERLESS_BASE_URL` | Auto Detect | Unset, Trishul tries ports 8088, 8090, 8787 and 11434 on `127.0.0.1`, `localhost` and `[::1]` and keeps the first online or unauthorized hit. A pasted URL is normalized to `host/v1`, never `host/v1/v1` |
| `METERLESS_TOKEN` / `METERLESS_TOKEN_FILE` | `<stateDir>/proxy-token` | Sent as a bearer token. On macOS the runtime writes it to `~/Library/Application Support/ai.meterless.runtime/proxy-token`. The placeholder `rt-local` is rejected |
| `METERLESS_MODE` | `auto` | `auto` uses the `meterless/auto` routing mode; `nemotron` picks a Nemotron route from `GET /v1/models` |
| `METERLESS_MODEL` | none | Pins one model id; it must be listed by `GET /v1/models` |
| `METERLESS_TIMEOUT` | `180` | Seconds per completion |
| `METERLESS_APP`, `METERLESS_SCOPE` | `trishul`, `user` | Sent as the `meterless-app` and `meterless-scope` headers |

Restart the API after editing `.env`. `GET /api/meterless/status` reports `online`, `unauthorized`, or `offline`, and the model it would use. `GET /healthz` on the runtime only shows the process is up, so the state comes from `GET /v1/models`: a 401 or 403 is `unauthorized`, a 200 listing `meterless/*` routing modes is `online`, and anything else is `offline`. The review page shows the same state, lets you switch between Auto and Nemotron for each review, and shows a token field when the runtime is unauthorized. A token entered there lasts until the API restarts and is never written to disk. Every review response includes `model` with the provider, the model id, and the mode it ran in.

## Use it in a coding assistant

The `.agents` directory holds a quality-coach mode, its rules, and the `coach` and `review-lens` skills. Open this repository in a coding assistant that loads custom modes and skills from it. In chat, type `/` and choose `coach`. `/quality-coach` only switches into the reviewer role. An assistant's built-in `/review` is a separate command and does not use these rules.

The quality-coach mode can read the repo. It cannot edit files or run a shell. Paste the diff yourself, then send the command. The assistant replies with a summary: what changed, the readiness, and finding counts. It lists each finding only after you ask for the detail. It does not comment on GitHub.

For uncommitted work, paste the output of these commands and send `/coach`. Untracked files from the third command are reviewed as additions and are not staged.

```bash
git diff
git diff --cached
git ls-files --others --exclude-standard
```

For a branch, paste `git diff main...HEAD` and send `/coach main`. A branch name is compared with `HEAD` only, so uncommitted edits stay out of the review. If you pass a range that already contains `..` or `...`, that range is the whole review.

The assistant then lists bug, security, test, performance, and maintainability findings that cite an added line, explains each one, recommends a fix, and writes a short summary. It does not change the code. `.trishul.yml` still sets the profile.

## CI/CD

`.github/workflows/ci-cd.yml` runs on every pull request and on pushes to `main`:

| Job | Runs on | What it does |
|---|---|---|
| API tests | PRs and `main` | `pytest` on Python 3.11 and 3.12, and checks that the Vercel function imports with `api/requirements.txt` |
| Web build | PRs and `main` | `npm ci` and `vite build` for `apps/web` |
| Docker image | PRs and `main` | Builds the `Dockerfile`; on `main` it pushes `ghcr.io/<owner>/<repo>:latest` and a `sha-` tag |
| Deploy to Vercel | `main` only | Deploys production after the tests and the build pass, then checks `/api/health` |

The deploy job needs the repository secrets `VERCEL_TOKEN`, `VERCEL_ORG_ID` and `VERCEL_PROJECT_ID` (the last two are in `.vercel/project.json` after `vercel link`). Without them it skips and says so in the job summary. If the Vercel project is already connected to this GitHub repository, turn off one of the two deploy paths so `main` is not deployed twice.

## Tests

```powershell
pytest
```

## Current status

Working: repository metadata, working/staged/commit-range diffs (including renames, spaced paths, and untracked files), heuristic bug/security/test/performance/maintainability review, optional OpenAI review, finding verification, per-line fixes, optional GitHub posting with `--publish`, the review API, the review page, Zetaris evidence on each finding, and a coding-assistant quality coach at `/coach`.

`tests/test_benchmark.py` checks the planted sample and a clean change that already has tests.
