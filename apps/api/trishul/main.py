import os
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from .config import ConfigError, get_settings, load_env, resolve_repository, route_review_source
from .evidence import EvidenceService, evidence_settings
from .github import GitHubClient, GitHubError
from .meterless import MeterlessRuntime, meterless_settings, set_session_token, token_problem
from .fixes import prepare_fix
from .orchestrator import ReviewOrchestrator
from .schemas import EvidenceQuery, Finding, FixRequest, MeterlessStatus, MeterlessToken, FixResponse, FixSession, ReviewRequest, ReviewResponse
from .workflow import FixWorkflow

settings = get_settings()
app = FastAPI(title="Trishul", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type"],
)
orchestrator = ReviewOrchestrator()
fix_workflow = FixWorkflow()
WEB_ROOT = Path(__file__).parents[2] / "web"
WEB_DIST_INDEX = WEB_ROOT / "dist" / "index.html"


def require_token(authorization: str | None = Header(default=None)) -> None:
    token = get_settings().api_token
    if not token:
        return
    if authorization != f"Bearer {token}":
        raise HTTPException(status_code=401, detail="Unauthorized")


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/workspace")
def workspace() -> dict[str, str | bool]:
    # A hosted deployment has no local working tree to review. Vercel sets
    # VERCEL; TRISHUL_WORKSPACE overrides the detection either way.
    load_env()
    mode = os.environ.get("TRISHUL_WORKSPACE", "").strip().lower()
    if mode not in ("local", "hosted"):
        mode = "hosted" if os.environ.get("VERCEL") else "local"
    return {"mode": mode, "local_reviews": mode == "local"}


@app.post("/api/reviews", response_model=ReviewResponse)
async def create_review(request: ReviewRequest, _: None = Depends(require_token)) -> ReviewResponse:
    try:
        return await orchestrator.review(
            request.repository_path,
            request.diff_source,
            request.commit_range,
            request.pull_request,
            request.publish,
            request.model_mode,
        )
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/evidence/status")
def evidence_status(_: None = Depends(require_token)) -> dict[str, bool]:
    settings = evidence_settings()
    return {"zetaris": settings.configured, "history": bool(settings.history_dsn)}


@app.post("/api/evidence", response_model=EvidenceQuery)
def finding_evidence(finding: Finding, _: None = Depends(require_token)) -> EvidenceQuery:
    service = EvidenceService.from_env()
    if service is None:
        raise HTTPException(status_code=400, detail="Set ZETARIS_REST_URL, and ZETARIS_API_KEY or ZETARIS_USERNAME and ZETARIS_PASSWORD, to query Zetaris")
    return service.query(finding)


@app.get("/api/meterless/status", response_model=MeterlessStatus)
async def meterless_status(mode: str | None = None, _: None = Depends(require_token)) -> MeterlessStatus:
    return await MeterlessRuntime().status("nemotron" if mode == "nemotron" else None)


@app.post("/api/meterless/token", response_model=MeterlessStatus)
async def meterless_token(request: MeterlessToken, _: None = Depends(require_token)) -> MeterlessStatus:
    problem = token_problem(request.token.strip())
    if problem:
        raise HTTPException(status_code=400, detail=problem)
    previous = meterless_settings()
    set_session_token(request.token)
    status = await MeterlessRuntime().status()
    if status.state == "unauthorized":
        # Keep whatever worked before rather than a token the runtime refused.
        set_session_token(previous.token if previous.token_source == "page" else None)
    return status


def repository_for_fix(repository_path: str | None, relative_file: str) -> Path:
    _local, _pull, codebase = route_review_source(repository_path, None)
    if codebase:
        try:
            return GitHubClient().materialize_file(codebase, relative_file)
        except GitHubError as exc:
            raise ConfigError(str(exc)) from exc
    return resolve_repository(repository_path, get_settings())


@app.post("/api/fixes/preview", response_model=FixResponse)
def preview_fix(request: FixRequest, _: None = Depends(require_token)) -> FixResponse:
    try:
        repository = repository_for_fix(request.repository_path, request.finding.file)
        return prepare_fix(repository, request.finding)
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/fix-sessions", response_model=FixSession)
def create_fix_session(request: FixRequest, _: None = Depends(require_token)) -> FixSession:
    try:
        repository = repository_for_fix(request.repository_path, request.finding.file)
        return fix_workflow.create(repository, request.finding, request.review_id)
    except (ConfigError, ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/fix-sessions/{session_id}", response_model=FixSession)
def get_fix_session(session_id: str, _: None = Depends(require_token)) -> FixSession:
    try:
        return fix_workflow.get(session_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/fix-sessions/{session_id}/approve", response_model=FixSession)
def approve_fix_session(session_id: str, _: None = Depends(require_token)) -> FixSession:
    try:
        return fix_workflow.approve(session_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/fix-sessions/{session_id}/verify", response_model=FixSession)
def verify_fix_session(session_id: str, _: None = Depends(require_token)) -> FixSession:
    try:
        return fix_workflow.verify(session_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/fix-sessions/{session_id}/rereview", response_model=FixSession)
async def rereview_fix_session(session_id: str, _: None = Depends(require_token)) -> FixSession:
    try:
        return await fix_workflow.rereview(session_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/fix-sessions/{session_id}/apply", response_model=FixSession)
def apply_fix_session(session_id: str, _: None = Depends(require_token)) -> FixSession:
    try:
        return fix_workflow.apply(session_id, get_settings())
    except (ConfigError, ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/fix-sessions/{session_id}/discard", response_model=FixSession)
def discard_fix_session(session_id: str, _: None = Depends(require_token)) -> FixSession:
    try:
        return fix_workflow.discard(session_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    # Vite owns the frontend build. Keep the source page as a useful fallback
    # for API-only installs, while serving the compiled app when available.
    return FileResponse(WEB_DIST_INDEX if WEB_DIST_INDEX.exists() else WEB_ROOT / "index.html")
