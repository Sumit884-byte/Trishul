import asyncio

from .agents import ReviewAgent
from .config import ConfigError, get_settings, resolve_repository
from .diff import DiffError, DiffParser
from .factory import build_agents
from .github import GitHubClient, GitHubError, PullRequestSnapshot
from .orchestration import build_orchestration, merge_findings, plan
from .repository import RepositoryAnalyzer, public_repository
from .readiness import calculate_readiness
from .impact import build_impact_map
from .context import attach_code_context
from .reviewconfig import apply_ignores, load_review_config
from .schemas import ChangeSummary, RepositorySummary, ReviewResponse
from .verify import verify_findings
from .walkthrough import build_walkthrough


class ReviewOrchestrator:
    def __init__(
        self,
        agents: list[ReviewAgent] | None = None,
        analyzer: RepositoryAnalyzer | None = None,
        parser: DiffParser | None = None,
        github: GitHubClient | None = None,
    ):
        self.agents = agents
        self.analyzer = analyzer or RepositoryAnalyzer()
        self.parser = parser or DiffParser()
        self.github = github or GitHubClient()

    async def review(
        self,
        repository_path: str | None,
        diff_source: str,
        commit_range: str | None = None,
        pull_request: str | None = None,
    ) -> ReviewResponse:
        settings = get_settings()
        target = resolve_repository(repository_path, settings)
        repository = await asyncio.to_thread(self.analyzer.analyze, str(target))
        snapshot: PullRequestSnapshot | None = None
        if pull_request and pull_request.strip():
            try:
                snapshot = await asyncio.to_thread(self.github.load, target, pull_request.strip(), settings)
            except GitHubError as exc:
                return self._failed(repository, diff_source, [str(exc)], settings.max_context_files)
            change = snapshot.change
            repository = snapshot.summary
        else:
            try:
                change = await asyncio.to_thread(self.parser.parse, str(target), diff_source, commit_range)
            except DiffError as exc:
                return self._failed(repository, diff_source, [str(exc)], settings.max_context_files)
        config = load_review_config(target)
        change, ignored = apply_ignores(change, config.ignore)
        try:
            agents = self.agents if self.agents is not None else build_agents(settings)
        except ConfigError as exc:
            return self._failed(repository, change.source, [str(exc)], settings.max_context_files, change)

        assignments = plan(agents, change)
        selected = [agent for agent, assignment in zip(agents, assignments) if assignment.selected]
        results = await asyncio.gather(*(agent.review(repository, change) for agent in selected), return_exceptions=True)
        findings = []
        errors = []
        successful: list[str] = []
        for agent, result in zip(selected, results):
            if isinstance(result, Exception):
                errors.append(f"{agent.name}: {result}")
            else:
                successful.append(agent.name)
                findings.extend(item.model_copy(update={"agent": agent.name}) for item in result)
        verified, verification = verify_findings(findings, change)
        verified, merged = merge_findings(verified)
        verified = attach_code_context(target, verified)
        reported = verified
        if config.profile == "chill":
            reported = [item for item in reported if item.severity == "high"]
        reported = [
            item.model_copy(update={"nit": item.severity == "low" and config.profile != "assertive"})
            for item in reported
        ]
        walkthrough = build_walkthrough(change, verified, ignored, config.profile)
        orchestration = build_orchestration(assignments, reported, merged)
        if change.truncated:
            errors.append("Diff patch was truncated before review.")
        reported.sort(key=lambda item: ({"high": 0, "medium": 1, "low": 2}[item.severity], -item.confidence))
        github_publish = None
        if snapshot is not None and successful:
            try:
                github_publish = await asyncio.to_thread(
                    self.github.publish,
                    snapshot,
                    successful,
                    reported,
                    walkthrough,
                    config.profile,
                )
                errors.extend(github_publish.errors)
            except GitHubError as exc:
                errors.append(str(exc))
        if errors and not any(not message.startswith("Diff patch") for message in errors):
            status = "completed"
        elif errors and (reported or successful):
            status = "partial"
        elif errors:
            status = "failed"
        else:
            status = "completed"
        score, readiness_status, readiness_reasons = calculate_readiness(reported, verification, errors, config.block_merge_on)
        return ReviewResponse(
            repository=public_repository(repository, settings.max_context_files),
            change=change,
            status=status,
            findings=reported,
            agents=[agent.name for agent in selected],
            errors=errors,
            verification=verification,
            github=github_publish,
            walkthrough=walkthrough,
            orchestration=orchestration,
            readiness={"score": score, "status": readiness_status, "reasons": readiness_reasons},
            impact=build_impact_map(repository, change),
            policy={
                "profile": config.profile,
                "ignored_patterns": list(config.ignore),
                "block_merge_on": list(config.block_merge_on),
                "critical_paths": list(config.critical_paths),
            },
        )

    def _failed(
        self,
        repository: RepositorySummary,
        source: str,
        errors: list[str],
        limit: int,
        change: ChangeSummary | None = None,
    ) -> ReviewResponse:
        return ReviewResponse(
            repository=public_repository(repository, limit),
            change=change or ChangeSummary(source=source),
            status="failed",
            errors=errors,
        )
