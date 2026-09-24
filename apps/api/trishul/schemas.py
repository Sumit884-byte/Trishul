from typing import Literal

from pydantic import BaseModel, Field


Severity = Literal["high", "medium", "low"]
Category = Literal["bug", "security", "test", "performance", "maintainability"]
DiffSource = Literal["working", "staged", "committed"]
ReviewStatus = Literal["completed", "partial", "failed"]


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
    agent: str = ""
    suggestion: str | None = None
    nit: bool = False


class RepositorySummary(BaseModel):
    name: str
    branch: str
    commit: str | None = None
    languages: list[str] = []
    frameworks: list[str] = []
    files: list[str] = []
    test_files: list[str] = []
    config_files: list[str] = []
    file_count: int = 0
    files_truncated: bool = False


class ChangedFile(BaseModel):
    path: str
    status: Literal["added", "modified", "deleted", "renamed", "copied"] = "modified"
    additions: int = 0
    deletions: int = 0
    previous_path: str | None = None


class ChangeSummary(BaseModel):
    source: str
    files: list[ChangedFile] = []
    additions: int = 0
    deletions: int = 0
    patch: str = Field(default="", exclude=True)
    truncated: bool = False


class ReviewRequest(BaseModel):
    repository_path: str | None = None
    diff_source: DiffSource = "working"
    commit_range: str | None = None
    pull_request: str | None = None


class FixRequest(BaseModel):
    repository_path: str | None = None
    finding: Finding


class FixResponse(BaseModel):
    status: Literal["verified", "failed"]
    file: str
    line: int
    diff: str = ""
    verification: list[str] = []
    error: str | None = None


class AgentReviewPost(BaseModel):
    agent: str
    url: str | None = None
    inline_comments: int = 0


class GitHubPublish(BaseModel):
    repository: str
    pull_request: int
    url: str
    reviews: list[AgentReviewPost] = []
    errors: list[str] = []


class CheckItem(BaseModel):
    label: str
    passed: bool


class WalkthroughFile(BaseModel):
    path: str
    status: str
    additions: int
    deletions: int
    notes: str


class Walkthrough(BaseModel):
    effort: Literal["trivial", "small", "medium", "large"]
    summary: str
    files: list[WalkthroughFile] = []
    diagram: str = ""
    checks: list[CheckItem] = []
    ignored: list[str] = []
    profile: str = "balanced"


class VerificationSummary(BaseModel):
    checked: int
    kept: int
    dropped: int


class ReviewResponse(BaseModel):
    repository: RepositorySummary
    change: ChangeSummary
    status: ReviewStatus
    findings: list[Finding] = []
    agents: list[str] = []
    errors: list[str] = []
    verification: VerificationSummary | None = None
    github: GitHubPublish | None = None
    walkthrough: Walkthrough | None = None
