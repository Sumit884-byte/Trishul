from .agents import BugAgent, DocsAgent, MaintainabilityAgent, PerformanceAgent, ReviewAgent, SecurityAgent, TestGapAgent
from .config import ConfigError, Settings
from .meterless import MeterlessReviewAgent, MeterlessRuntime, ModelMode
from .providers import OpenAIReviewAgent


def build_agents(settings: Settings, model_mode: ModelMode | None = None) -> list[ReviewAgent]:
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
    if settings.llm_provider == "meterless":
        # The deterministic specialists still run, so a runtime outage leaves
        # a partial review instead of none.
        return [
            MeterlessReviewAgent(settings, MeterlessRuntime(), model_mode),
            BugAgent(),
            SecurityAgent(),
            TestGapAgent(),
            DocsAgent(),
        ]
    raise ConfigError(f"Unknown TRISHUL_LLM_PROVIDER '{settings.llm_provider}'")
