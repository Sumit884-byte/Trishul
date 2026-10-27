import asyncio
import inspect
from pathlib import Path

from .agents import DOC_SUFFIXES, MaintainabilityAgent, ReviewAgent
from .ci import gather_ci
from .config import ConfigError, get_settings, resolve_repository, route_review_source
from .diff import DiffError, DiffParser
from .evidence import EvidenceService
from .factory import build_agents
from .github import GitHubClient, GitHubError, PullRequestSnapshot
from .lens import read_lens
from .orchestration import build_orchestration, merge_findings, plan
from .peers import PEER_AGENT, consider_peers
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
        evidence: EvidenceService | None = None,
    ):
        self.agents = agents
        self.analyzer = analyzer or RepositoryAnalyzer()
        self.parser = parser or DiffParser()
        self.github = github or GitHubClient()
        self.evidence = evidence

    async def review(
        self,
        repository_path: str | None,
        diff_source: str,
        commit_range: str | None = None,
        pull_request: str | None = None,
        publish: bool = False,
        model_mode: str | None = None,
    ) -> ReviewResponse:
        settings = get_settings()
        repository_path, pull_request, codebase = route_review_source(repository_path, pull_request)
        target = resolve_repository(repository_path, settings)
        repository = await asyncio.to_thread(self.analyzer.analyze, str(target))
        snapshot: PullRequestSnapshot | None = None
        if codebase:
            try:
                change, repository, commit = await asyncio.to_thread(self.github.load_codebase, codebase)
            except GitHubError as exc:
                return self._failed(repository, diff_source, [str(exc)], settings.max_context_files)
            snapshot = PullRequestSnapshot(
                repository=codebase,
                number=0,
                url=f"https://github.com/{codebase}",
                commit=commit,
                head_ref=repository.branch,
                change=change,
                summary=repository,
            )
        elif pull_request and pull_request.strip():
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
        try:
            config = load_review_config(target)
        except ConfigError as exc:
            return self._failed(repository, change.source, [str(exc)], settings.max_context_files, change)
        change, ignored = apply_ignores(change, config.ignore)
        change = await asyncio.to_thread(self._load_documents, change, target, snapshot)
        try:
            agents = self.agents if self.agents is not None else build_agents(settings, model_mode)
        except ConfigError as exc:
            return self._failed(repository, change.source, [str(exc)], settings.max_context_files, change)

        for agent in agents:
            if isinstance(agent, MaintainabilityAgent):
                agent.large_change = config.large_change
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
        peer_arguments = []
        if snapshot is not None and snapshot.number and hasattr(self.github, "outside_comments"):
            try:
                outside = await asyncio.to_thread(self.github.outside_comments, snapshot)
            except GitHubError as exc:
                errors.append(f"Peer review: {exc}")
                outside = []
            peer_arguments, extra = consider_peers(outside, change, verified)
            if extra:
                extra_kept, extra_summary = verify_findings(extra, change)
                verified = [*verified, *extra_kept]
                verified, folded = merge_findings(verified)
                merged += folded
                verification = verification.model_copy(
                    update={
                        "checked": verification.checked + extra_summary.checked,
                        "kept": verification.kept + extra_summary.kept,
                        "dropped": verification.dropped + extra_summary.dropped,
                    }
                )
        verified = attach_code_context(target, verified)
        reported = verified
        if config.profile == "chill":
            reported = [item for item in reported if item.severity == "high"]
        reported = [
            item.model_copy(update={"nit": item.severity == "low" and config.profile != "assertive"})
            for item in reported
        ]
        walkthrough = build_walkthrough(change, verified, ignored, config.profile)
        brief = gather_ci(target, change, snapshot, self.github, reported)
        try:
            lens = read_lens(target, change, snapshot, self.github, brief)
        except Exception as exc:
            errors.append(f"Review lens: {exc}")
            lens = None
        orchestration = build_orchestration(assignments, reported, merged)
        if change.truncated:
            errors.append("Diff patch was truncated before review.")
        reported.sort(key=lambda item: ({"high": 0, "medium": 1, "low": 2}[item.severity], -item.confidence))
        publish_names = list(successful)
        if any(item.agent == PEER_AGENT for item in reported) and PEER_AGENT not in publish_names:
            publish_names.append(PEER_AGENT)
        github_publish = None
        if publish and snapshot is not None and snapshot.number and publish_names:
            try:
                github_publish = await asyncio.to_thread(
                    self.github.publish,
                    snapshot,
                    publish_names,
                    reported,
                    walkthrough,
                    config.profile,
                    **_publish_extra(self.github.publish, brief),
                )
                errors.extend(github_publish.errors)
            except GitHubError as exc:
                errors.append(str(exc))
        status = _review_status(errors, bool(reported), bool(successful))
        score, readiness_status, readiness_reasons = calculate_readiness(reported, verification, errors, config.block_merge_on)
        # Evidence explains a finding; it never changes the status or the score.
        evidence = self.evidence or EvidenceService.from_env()
        if evidence is not None and reported:
            reported, evidence_errors = await asyncio.to_thread(evidence.attach, reported)
            errors.extend(evidence_errors)
            # Record after querying so a review never cites its own findings.
            errors.extend(await asyncio.to_thread(evidence.record, repository.name, change.source, reported))
        model = next(
            (
                {"provider": agent.name, "model": agent.model_id, "mode": getattr(agent, "used_mode", None) or "auto"}
                for agent in selected
                if getattr(agent, "model_id", None)
            ),
            None,
        )
        return ReviewResponse(
            repository=public_repository(repository, settings.max_context_files),
            change=change,
            status=status,
            model=model,
            findings=reported,
            agents=[agent.name for agent in selected],
            errors=errors,
            verification=verification,
            github=github_publish,
            walkthrough=walkthrough,
            orchestration=orchestration,
            peers=peer_arguments,
            brief=brief,
            lens=lens,
            readiness={"score": score, "status": readiness_status, "reasons": readiness_reasons},
            impact=build_impact_map(repository, change),
            policy={
                "profile": config.profile,
                "ignored_patterns": list(config.ignore),
                "block_merge_on": list(config.block_merge_on),
                "critical_paths": list(config.critical_paths),
                "large_change": config.large_change,
            },
        )

    def _load_documents(
        self,
        change: ChangeSummary,
        repository: Path,
        snapshot: PullRequestSnapshot | None,
    ) -> ChangeSummary:
        documents: dict[str, str] = {}
        root = repository.resolve()
        for item in change.files:
            if Path(item.path).suffix.lower() not in DOC_SUFFIXES or item.additions <= 0:
                continue
            text = _read_doc(root, item.path)
            if text is None and snapshot is not None:
                try:
                    text = self.github.fetch_text(snapshot, item.path)
                except GitHubError:
                    text = None
            if text is not None:
                documents[item.path] = text
        if not documents:
            return change
        return change.model_copy(update={"documents": documents})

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


def _review_status(errors: list[str], reported: bool, successful: bool) -> str:
    if not errors or all(message.startswith("Diff patch") for message in errors):
        return "completed"
    if reported or successful:
        return "partial"
    return "failed"


def _publish_extra(publish, brief) -> dict:
    parameters = inspect.signature(publish).parameters
    if "brief" in parameters or any(item.kind == inspect.Parameter.VAR_KEYWORD for item in parameters.values()):
        return {"brief": brief}
    return {}


def _read_doc(root: Path, relative: str) -> str | None:
    path = (root / relative).resolve()
    if path != root and root not in path.parents:
        return None
    if not path.is_file():
        return None
    try:
        if path.stat().st_size > 200_000:
            return None
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
