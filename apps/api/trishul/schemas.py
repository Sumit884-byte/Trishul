from typing import Literal

from pydantic import BaseModel, Field


Severity = Literal["high", "medium", "low"]
Category = Literal["bug", "security", "test", "performance", "maintainability", "documentation"]
DiffSource = Literal["working", "staged", "committed"]
ReviewStatus = Literal["completed", "partial", "failed"]
ModelMode = Literal["auto", "nemotron"]


class EvidenceQuery(BaseModel):
    engine: str = "Zetaris"
    sql: str
    cwe_id: int | None = None
    columns: list[str] = []
    rows: list[list[str | int | float | bool | None]] = []
    error: str | None = None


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
    code_context: str | None = None
    evidence_query: EvidenceQuery | None = None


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
    documents: dict[str, str] = Field(default_factory=dict, exclude=True)
    truncated: bool = False


class ReviewRequest(BaseModel):
    repository_path: str | None = None
    diff_source: DiffSource = "working"
    commit_range: str | None = None
    pull_request: str | None = None
    publish: bool = False
    model_mode: ModelMode | None = None


class FixRequest(BaseModel):
    repository_path: str | None = None
    finding: Finding
    review_id: str = "local-review"


class FixResponse(BaseModel):
    status: Literal["verified", "failed"]
    file: str
    line: int
    diff: str = ""
    verification: list[str] = []
    error: str | None = None


FixStatus = Literal["created", "previewed", "approved", "verifying", "verified", "verification_failed", "re_reviewed", "ready_to_apply", "applied_to_worktree", "discarded"]


class CommandResult(BaseModel):
    command: str
    category: str
    status: Literal["passed", "failed", "skipped", "timed_out", "unavailable"]
    exit_code: int | None = None
    duration: float = 0
    output: str = ""


class VerificationResult(BaseModel):
    status: Literal["passed", "failed", "partial", "not_run"] = "not_run"
    commands_run: list[CommandResult] = []
    passed: list[str] = []
    failed: list[str] = []
    skipped: list[str] = []
    duration: float = 0
    before: "VerificationResult | None" = None
    after: "VerificationResult | None" = None


class FindingComparison(BaseModel):
    finding: Finding
    status: Literal["resolved", "still_present", "new", "changed", "duplicate"]
    evidence: str


class FixSession(BaseModel):
    session_id: str
    review_id: str
    finding_id: str
    repository_path: str
    source_revision: str | None = None
    workspace_path: str | None = None
    finding: Finding
    patch: str = ""
    status: FixStatus = "created"
    verification: VerificationResult | None = None
    before_findings: list[Finding] = []
    after_findings: list[Finding] = []
    comparison: list[FindingComparison] = []
    created_at: str
    updated_at: str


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


CIStatus = Literal["passed", "failed", "skipped", "configured", "unknown"]
Verdict = Literal["Approve", "Request Changes", "Comment"]


class CIJob(BaseModel):
    name: str
    status: CIStatus
    detail: str


class CISummary(BaseModel):
    available: bool
    note: str
    jobs: list[CIJob] = []
    coverage: str


class ReviewBrief(BaseModel):
    ci: CISummary
    verdict: Verdict
    justification: str


class ReviewLens(BaseModel):
    author: str = "Review lens"
    user_change: str
    signals: list[str] = []
    questions: list[str] = []
    test_gaps: list[str] = []
    related_tests: list[str] = []


class VerificationSummary(BaseModel):
    checked: int
    kept: int
    dropped: int


class MergeReadiness(BaseModel):
    score: int = Field(ge=0, le=100)
    status: Literal["READY TO MERGE", "NEEDS ATTENTION", "BLOCKED"]
    reasons: list[str] = []


class ImpactEdge(BaseModel):
    source: str
    target: str
    relation: str


class ImpactSummary(BaseModel):
    changed_files: list[str] = []
    related_tests: list[str] = []
    risk_areas: list[str] = []
    edges: list[ImpactEdge] = []


class AgentAssignment(BaseModel):
    agent: str
    selected: bool
    reason: str


class Orchestration(BaseModel):
    strategy: str
    assignments: list[AgentAssignment] = []
    summary: str


class PeerArgument(BaseModel):
    tool: str
    stance: Literal["agree", "disagree"]
    file: str | None = None
    line: int | None = None
    reason: str
    adopted: bool = False


class ReviewPolicy(BaseModel):
    profile: str = "balanced"
    ignored_patterns: list[str] = []
    block_merge_on: list[str] = []
    critical_paths: list[str] = []
    large_change: int = 300


class MeterlessStatus(BaseModel):
    state: Literal["online", "unauthorized", "offline"]
    active: bool = False
    base_url: str
    mode: ModelMode = "auto"
    process_up: bool = False
    models: list[str] = []
    model: str | None = None
    token_source: str = "none"
    detail: str | None = None


class ModelInfo(BaseModel):
    provider: str
    model: str
    mode: ModelMode = "auto"


class MeterlessToken(BaseModel):
    token: str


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
    orchestration: Orchestration | None = None
    peers: list[PeerArgument] = []
    brief: ReviewBrief | None = None
    lens: ReviewLens | None = None
    readiness: MergeReadiness | None = None
    impact: ImpactSummary | None = None
    policy: ReviewPolicy | None = None
    model: ModelInfo | None = None
