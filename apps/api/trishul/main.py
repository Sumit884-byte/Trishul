from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from .config import ConfigError, get_settings
from .config import resolve_repository
from .fixes import prepare_fix
from .orchestrator import ReviewOrchestrator
from .schemas import FixRequest, FixResponse, ReviewRequest, ReviewResponse

settings = get_settings()
app = FastAPI(title="Trishul", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type"],
)
orchestrator = ReviewOrchestrator()
WEB_ROOT = Path(__file__).parents[2] / "web"


def require_token(authorization: str | None = Header(default=None)) -> None:
    token = get_settings().api_token
    if not token:
        return
    if authorization != f"Bearer {token}":
        raise HTTPException(status_code=401, detail="Unauthorized")


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/reviews", response_model=ReviewResponse)
async def create_review(request: ReviewRequest, _: None = Depends(require_token)) -> ReviewResponse:
    try:
        return await orchestrator.review(
            request.repository_path,
            request.diff_source,
            request.commit_range,
            request.pull_request,
        )
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/fixes/preview", response_model=FixResponse)
def preview_fix(request: FixRequest, _: None = Depends(require_token)) -> FixResponse:
    try:
        repository = resolve_repository(request.repository_path, get_settings())
        return prepare_fix(repository, request.finding)
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(WEB_ROOT / "index.html")
