from pathlib import Path

from apps.api.trishul.context import attach_code_context
from apps.api.trishul.schemas import Finding


def test_context_includes_nearby_numbered_lines(tmp_path: Path):
    (tmp_path / "app.py").write_text("one\ntwo\nbad\nfour\nfive\n")
    finding = Finding(
        severity="high", category="bug", file="app.py", line=3,
        title="Bad", description="d", evidence="e", confidence=0.9,
    )
    result = attach_code_context(tmp_path, [finding])[0]
    assert "    3 | bad" in result.code_context
    assert "    1 | one" in result.code_context
