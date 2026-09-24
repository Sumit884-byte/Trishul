import asyncio

from .agents import ReviewAgent
from .diff import DiffParser
from .repository import RepositoryAnalyzer
from .schemas import ReviewResponse


class ReviewOrchestrator:
    def __init__(self, agents: list[ReviewAgent], analyzer: RepositoryAnalyzer | None = None, parser: DiffParser | None = None):
        self.agents = agents
        self.analyzer = analyzer or RepositoryAnalyzer()
        self.parser = parser or DiffParser()

    async def review(self, repository_path: str | None, diff_source: str, commit_range: str | None = None) -> ReviewResponse:
        repository = self.analyzer.analyze(repository_path)
        change = self.parser.parse(repository_path, diff_source, commit_range)
        results = await asyncio.gather(*(agent.review(repository, change) for agent in self.agents), return_exceptions=True)
        findings = []
        errors = []
        for agent, result in zip(self.agents, results):
            if isinstance(result, Exception):
                errors.append(f"{agent.name}: {result}")
            else:
                findings.extend(result)
        findings.sort(key=lambda item: ({"high": 0, "medium": 1, "low": 2}[item.severity], -item.confidence))
        return ReviewResponse(repository=repository, change=change, status="failed" if errors else "completed", findings=findings, agents=[a.name for a in self.agents], errors=errors)
