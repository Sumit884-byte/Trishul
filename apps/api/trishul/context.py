from pathlib import Path

from .schemas import Finding


def attach_code_context(repository: Path, findings: list[Finding], radius: int = 2) -> list[Finding]:
    enriched: list[Finding] = []
    root = repository.resolve()
    for finding in findings:
        target = (root / finding.file).resolve()
        if root not in target.parents or not target.is_file():
            enriched.append(finding)
            continue
        try:
            lines = target.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            enriched.append(finding)
            continue
        start = max(0, finding.line - 1 - radius)
        end = min(len(lines), finding.line + radius)
        context = "\n".join(f"{index + 1:>5} | {lines[index]}" for index in range(start, end))
        enriched.append(finding.model_copy(update={"code_context": context}))
    return enriched
