from typing import Literal

from pydantic import BaseModel, Field


Severity = Literal["high", "medium", "low"]
Category = Literal["bug", "security", "test", "performance", "maintainability"]


class Finding(BaseModel):
    severity: Severity
    category: Category
    file: str
    line: int = Field(ge=1)
    title: str
    description: str
    evidence: str
    confidence: float = Field(ge=0, le=1)
    suggested_fix: str | None = None
    requires_human_review: bool = True


class RepositorySummary(BaseModel):
    name: str
    branch: str
    commit: str | None = None
    languages: list[str] = []
    frameworks: list[str] = []
    files: list[str] = []
    test_files: list[str] = []
    config_files: list[str] = []


class ChangedFile(BaseModel):
    path: str
    status: str
    additions: int = 0
    deletions: int = 0


class ChangeSummary(BaseModel):
    source: str
    files: list[ChangedFile] = []
    additions: int = 0
    deletions: int = 0
    patch: str = ""


class ReviewRequest(BaseModel):
    repository_path: str | None = None
    diff_source: Literal["working", "staged", "committed"] = "working"
    commit_range: str | None = None


class ReviewResponse(BaseModel):
    repository: RepositorySummary
    change: ChangeSummary
    status: Literal["completed", "failed"]
    findings: list[Finding] = []
    agents: list[str] = []
    errors: list[str] = []
