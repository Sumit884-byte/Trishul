from pathlib import Path

from .schemas import ChangeSummary, ImpactEdge, ImpactSummary, RepositorySummary


def build_impact_map(repository: RepositorySummary, change: ChangeSummary) -> ImpactSummary:
    changed = [item.path for item in change.files]
    tests = []
    edges = []
    risk_areas = []
    for path in changed:
        if _is_test_path(path):
            continue
        stem = Path(path).stem.lower()
        related = [test for test in repository.test_files if stem in Path(test).stem.lower() or stem in test.lower()]
        for test in related:
            tests.append(test)
            edges.append(ImpactEdge(source=path, target=test, relation="covered by"))
        lowered = path.lower()
        if any(token in lowered for token in ("auth", "permission", "role", "token", "login")):
            risk_areas.append("authorization and identity")
        if any(token in lowered for token in ("api", "route", "view", "controller")):
            risk_areas.append("external API behavior")
        if any(token in lowered for token in ("db", "database", "query", "model")):
            risk_areas.append("data access and persistence")
    if not tests and any(Path(path).suffix in {".py", ".js", ".ts", ".tsx"} for path in changed):
        risk_areas.append("test coverage")
    return ImpactSummary(
        changed_files=changed,
        related_tests=sorted(set(tests)),
        risk_areas=sorted(set(risk_areas)),
        edges=edges,
    )


def _is_test_path(path: str) -> bool:
    name = Path(path).name
    return name.startswith("test_") or "/tests/" in f"/{path}" or path.startswith("tests/")
