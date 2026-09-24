from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from .agents import MockBugAgent
from .orchestrator import ReviewOrchestrator
from .schemas import ReviewRequest, ReviewResponse

app = FastAPI(title="Trishul", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
orchestrator = ReviewOrchestrator([MockBugAgent()])
WEB_ROOT = Path(__file__).parents[2] / "web"


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/reviews", response_model=ReviewResponse)
async def create_review(request: ReviewRequest) -> ReviewResponse:
    return await orchestrator.review(request.repository_path, request.diff_source, request.commit_range)


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(WEB_ROOT / "index.html")
