import asyncio
from fastapi.testclient import TestClient

from apps.api.trishul.diff import DiffParser
from apps.api.trishul.main import app
from apps.api.trishul.orchestrator import ReviewOrchestrator
from apps.api.trishul.schemas import ChangeSummary, RepositorySummary
from apps.api.trishul.agents import MockBugAgent


def test_diff_parser_counts_added_lines(tmp_path):
    import subprocess
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    (tmp_path / "x.py").write_text("print('x')\n")
    subprocess.run(["git", "add", "x.py"], cwd=tmp_path, check=True, capture_output=True)
    result = DiffParser().parse(str(tmp_path), "staged")
    assert result.files[0].path == "x.py"
    assert result.additions == 1


def test_mock_agent_returns_structured_finding():
    repo = RepositorySummary(name="demo", branch="main")
    change = ChangeSummary(source="working", files=[{"path": "app.py", "status": "modified", "additions": 2}])
    findings = asyncio.run(MockBugAgent().review(repo, change))
    assert findings[0].category == "bug"
    assert findings[0].confidence <= 1


def test_health_endpoint():
    response = TestClient(app).get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
