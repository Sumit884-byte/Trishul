from pathlib import Path

from apps.api.trishul.fixes import prepare_fix
from apps.api.trishul.schemas import Finding


def test_fix_preview_isolated_and_verified(tmp_path: Path):
    target = tmp_path / "app.py"
    target.write_text("try:\n    work()\nexcept:\n    pass\n", encoding="utf-8")
    finding = Finding(
        severity="high", category="bug", file="app.py", line=3,
        title="Bare except", description="d", evidence="Added line 3: except:",
        confidence=0.9, suggested_fix="Catch a specific exception.",
        suggestion="except Exception as error:",
    )
    result = prepare_fix(tmp_path, finding)
    assert result.status == "verified"
    assert "except Exception as error:" in result.diff
    assert target.read_text(encoding="utf-8").splitlines()[2] == "except:"


def test_fix_preview_rejects_stale_line(tmp_path: Path):
    (tmp_path / "app.py").write_text("except ValueError:\n    pass\n", encoding="utf-8")
    finding = Finding(
        severity="high", category="bug", file="app.py", line=1,
        title="Bare except", description="d", evidence="Added line 1: except:",
        confidence=0.9, suggested_fix="d", suggestion="except Exception:",
    )
    result = prepare_fix(tmp_path, finding)
    assert result.status == "failed"
    assert "changed since the review" in result.error
