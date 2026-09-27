from pathlib import Path

from apps.api.trishul.verifier import ProjectVerifier


def test_verifier_selects_relevant_python_test(tmp_path: Path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_auth.py").write_text("def test_auth():\n    assert True\n")
    commands = ProjectVerifier(tmp_path, focus_file="app/auth.py").detect()
    test_command = next(command for category, command, _argv in commands if category == "tests")
    assert test_command.endswith("tests\\test_auth.py") or test_command.endswith("tests/test_auth.py")


def test_verifier_falls_back_to_full_suite(tmp_path: Path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_users.py").write_text("def test_users():\n    assert True\n")
    commands = ProjectVerifier(tmp_path, focus_file="app/auth.py").detect()
    test_command = next(command for category, command, _argv in commands if category == "tests")
    assert test_command == "python -m pytest -q"
