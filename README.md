# Trishul

Trishul is an AI-powered, repository-aware code review agent. This first vertical slice analyzes a local repository, parses a Git diff, runs a structured mock bug reviewer, and presents the review in a small web UI.

## Architecture

```text
Browser -> FastAPI /api/reviews -> ReviewOrchestrator
                              -> RepositoryAnalyzer
                              -> DiffParser
                              -> MockBugAgent
```

The backend is intentionally provider- and agent-friendly: agents implement a common async interface and return validated `Finding` objects. The mock agent makes the slice deterministic while the provider abstraction and specialist-agent boundaries can be expanded in later iterations.

## Setup

Requires Python 3.11+.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn apps.api.trishul.main:app --reload
```

Open http://127.0.0.1:8000. The API docs are available at http://127.0.0.1:8000/docs.

## Environment

Copy `.env.example` to `.env`. No API key is needed for the mock reviewer.

## Tests

```powershell
pytest
```

## Current status

Working: repository metadata detection, working/staged/commit-range diff parsing, structured finding schemas, mock BugAgent, async orchestration, review API, and review dashboard.

Remaining: real LLM providers, security/test/performance agents, finding verification, isolated fix generation, sample repository, benchmark suite, and production frontend tooling.
