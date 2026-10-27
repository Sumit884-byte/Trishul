import json
import re

import httpx
from pydantic import ValidationError

from .agents import ReviewAgent
from .config import Settings
from .schemas import ChangeSummary, Finding, RepositorySummary


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)

_SYSTEM = """You are a code review agent. Review only added lines in the unified diff.
Return a JSON array. Each item must use these fields: severity (high, medium, or low), category (bug, security, test, performance, or maintainability), file, line, title, description, evidence, confidence, suggested_fix.
line is the new-file line number of an added line. If nothing is wrong, return [].
Do not report style nits. Do not invent files or lines that are not in the diff."""


class OpenAIReviewAgent(ReviewAgent):
    name = "OpenAI Review"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        self.settings = settings
        self.client = client

    def assign(self, change: ChangeSummary) -> tuple[bool, str]:
        if change.patch.strip():
            return True, "Reviews the full diff with the configured model"
        return False, "The diff has no patch to send"

    async def target(self) -> tuple[str, dict[str, str], str, float]:
        """Return the completions URL, request headers, model id, and timeout."""
        headers = {"Authorization": f"Bearer {self.settings.openai_api_key}"}
        return f"{self.settings.openai_base_url}/chat/completions", headers, self.settings.openai_model, 30

    async def review(self, repository: RepositorySummary, change: ChangeSummary) -> list[Finding]:
        patch = change.patch.strip()
        if not patch:
            return []
        url, headers, model, timeout = await self.target()
        payload = {
            "model": model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": _SYSTEM},
                {
                    "role": "user",
                    "content": (
                        f"Repository: {repository.name}\nBranch: {repository.branch}\n\n"
                        f"{patch[:24000]}"
                    ),
                },
            ],
        }
        if self.client is not None:
            response = await self.client.post(url, json=payload, headers=headers)
        else:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(url, json=payload, headers=headers)
        response.raise_for_status()
        body = response.json()
        content = body["choices"][0]["message"]["content"]
        return _parse_findings(content)


def _parse_findings(content: str) -> list[Finding]:
    text = _FENCE.sub("", content.strip())
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("Model response was not valid JSON") from exc
    if isinstance(data, dict):
        data = data.get("findings", [])
    if not isinstance(data, list):
        raise ValueError("Model response did not contain a finding list")
    findings: list[Finding] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        try:
            finding = Finding(**item)
        except ValidationError:
            continue
        findings.append(finding.model_copy(update={"requires_human_review": True}))
    return findings
