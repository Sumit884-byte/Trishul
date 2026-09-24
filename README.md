# Trishul

Trishul is an AI-powered, repository-aware code review agent. It reviews a local git diff or a GitHub pull request, writes a walkthrough and pre-merge checklist, and shows findings in a small web UI. With a pull request selected, each agent also submits its own GitHub review, including committable suggestions where a one-line fix is safe.

## Architecture

```text
Browser -> FastAPI /api/reviews -> ReviewOrchestrator
                              -> RepositoryAnalyzer
                              -> DiffParser
                              -> Bug, Security, Test, Performance, Maintainability agents
                              -> Finding verification
```

`CODELENS_LLM_PROVIDER=mock` runs those deterministic checkers against added lines. `CODELENS_LLM_PROVIDER=openai` sends the diff to an OpenAI-compatible chat API when `OPENAI_API_KEY` is set. Every finding must cite an added line; verification drops anything else. One agent failure leaves the other findings in place and marks the review `partial`.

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

## Environment

Copy `.env.example` to `.env`. No API key is needed for the mock reviewer.

`CODELENS_ALLOWED_ROOT` confines `repository_path` to that directory. The response omits the raw patch and caps the file list at `CODELENS_MAX_CONTEXT_FILES`. Set `CODELENS_API_TOKEN` to require `Authorization: Bearer` on `POST /api/reviews`. The page can review the working tree, the index, or a commit range; `examples/sample_app` is a planted bug fixture.

Enter a pull request URL, `owner/repo#123`, or a number. Trishul reviews that pull request diff, posts a walkthrough, and each agent submits its own GitHub review. Comments on a single changed line can include a committable suggestion. A number uses `CODELENS_GITHUB_REPO` or the `origin` remote. Publishing uses the GitHub CLI (`gh auth login`).

`.trishul.yml` sets `profile` to `chill` (high severity only), `balanced` (low-severity notes stay in the walkthrough), or `assertive` (nits are inline comments). `ignore` adds path globs on top of the default lockfile and generated-file skips.

Before opening a pull request, run the local review and click **Prepare isolated fix** on a high-confidence finding with a generated suggestion. Trishul applies it to a temporary copy, runs a safe syntax check, and shows the unified diff. Your working tree is never modified. The API is also available at `POST /api/fixes/preview`.

## Tests

```powershell
pytest
```

## Current status

Working: repository metadata, working/staged/commit-range diffs (including renames, spaced paths, and untracked files), heuristic bug/security/test/performance/maintainability review, optional OpenAI review, finding verification, per-line fixes, GitHub pull request reviews from each agent, the review API, and the review page.

`tests/test_benchmark.py` checks the planted sample and a clean change that already has tests.
