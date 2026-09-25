from .agents import ReviewAgent
from .schemas import AgentAssignment, ChangeSummary, Finding, Orchestration

_SEVERITY = {"high": 0, "medium": 1, "low": 2}


def plan(agents: list[ReviewAgent], change: ChangeSummary) -> list[AgentAssignment]:
    assignments = []
    for agent in agents:
        selected, reason = agent.assign(change)
        assignments.append(AgentAssignment(agent=agent.name, selected=selected, reason=reason))
    return assignments


def merge_findings(findings: list[Finding]) -> tuple[list[Finding], int]:
    grouped: dict[tuple[str, int, str], Finding] = {}
    order: list[tuple[str, int, str]] = []
    for item in findings:
        key = (item.file, item.line, item.title)
        current = grouped.get(key)
        if current is None:
            grouped[key] = item
            order.append(key)
            continue
        names: list[str] = []
        for name in (current.agent, item.agent):
            for part in name.split(", "):
                if part and part not in names:
                    names.append(part)
        representative = item if _SEVERITY[item.severity] < _SEVERITY[current.severity] else current
        grouped[key] = representative.model_copy(
            update={"agent": ", ".join(names), "confidence": max(current.confidence, item.confidence)}
        )
    return [grouped[key] for key in order], len(findings) - len(order)


def build_orchestration(assignments: list[AgentAssignment], findings: list[Finding], merged: int) -> Orchestration:
    selected = [item.agent for item in assignments if item.selected]
    skipped = [item for item in assignments if not item.selected]
    sentences = [f"Ran {_join(selected)} in parallel." if selected else "No specialist applied to this diff."]
    if skipped:
        detail = "; ".join(f"{item.agent}: {item.reason}" for item in skipped)
        sentences.append(f"Skipped {detail}.")
    if merged:
        sentences.append(f"Folded {merged} duplicate findings that cited the same line.")
    overlap = _overlap_note(findings)
    if overlap:
        sentences.append(overlap)
    return Orchestration(strategy="parallel specialists", assignments=assignments, summary=" ".join(sentences))


def _join(names: list[str]) -> str:
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} and {names[1]}"
    return ", ".join(names[:-1]) + f", and {names[-1]}"


def _overlap_note(findings: list[Finding]) -> str:
    counts: dict[tuple[str, int], int] = {}
    for item in findings:
        key = (item.file, item.line)
        counts[key] = counts.get(key, 0) + 1
    shared = [f"{path}:{line}" for (path, line), count in counts.items() if count > 1]
    if not shared:
        return ""
    return f"Specialists overlap on {', '.join(shared[:4])}."
