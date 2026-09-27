from apps.api.trishul.impact import build_impact_map
from apps.api.trishul.schemas import ChangeSummary, ChangedFile, RepositorySummary


def test_impact_map_links_changed_source_to_related_test():
    repository = RepositorySummary(
        name="demo", branch="main",
        files=["app/auth.py", "tests/test_auth.py"],
        test_files=["tests/test_auth.py"],
    )
    change = ChangeSummary(
        source="staged",
        files=[ChangedFile(path="app/auth.py", status="modified", additions=2)],
    )
    impact = build_impact_map(repository, change)
    assert impact.related_tests == ["tests/test_auth.py"]
    assert impact.edges[0].relation == "covered by"
    assert "authorization and identity" in impact.risk_areas
