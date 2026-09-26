from .agents import BugAgent, DocsAgent, MaintainabilityAgent, PerformanceAgent, ReviewAgent, SecurityAgent, TestGapAgent
from .config import ConfigError, Settings
from .providers import OpenAIReviewAgent


def build_agents(settings: Settings) -> list[ReviewAgent]:
    if settings.llm_provider == "mock":
        return [
            BugAgent(),
            SecurityAgent(),
            TestGapAgent(),
            PerformanceAgent(),
            MaintainabilityAgent(),
            DocsAgent(),
        ]
    if settings.llm_provider == "openai":
        if not settings.openai_api_key:
            raise ConfigError("OPENAI_API_KEY is required when TRISHUL_LLM_PROVIDER=openai")
        return [OpenAIReviewAgent(settings), DocsAgent()]
    raise ConfigError(f"Unknown TRISHUL_LLM_PROVIDER '{settings.llm_provider}'")
