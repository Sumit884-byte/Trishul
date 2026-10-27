from apps.api.trishul.lens import read_lens
from apps.api.trishul.schemas import CIJob, CISummary, ChangeSummary, ChangedFile, ReviewBrief


PATCH = """diff --git a/docs/overview.md b/docs/overview.md
--- a/docs/overview.md
+++ b/docs/overview.md
@@ -1,3 +1,3 @@
-Prefill uses NVLink between processes.
+Prefill across pods requires an RDMA-capable network.
+See [Enable RDMA transfer](#enable-rdma-transfer).
 Transport stays local.
"""

BODY = """# Overview

Prefill across pods requires an RDMA-capable network.
See [Enable RDMA transfer](#enable-rdma-transfer).
Transport stays local.

The host path still uses NVLink when both workers share a machine.
"""


def _change() -> ChangeSummary:
    return ChangeSummary(
        source="ai-dynamo/dynamo#15279",
        files=[ChangedFile(path="docs/overview.md", status="modified", additions=2, deletions=1)],
        additions=2,
        deletions=1,
        patch=PATCH,
        documents={"docs/overview.md": BODY},
    )


def test_lens_reads_the_doc_diff_and_skips_a_unit_test_for_markdown(tmp_path):
    brief = ReviewBrief(
        ci=CISummary(
            available=True,
            note="Read 1 check run.",
            jobs=[CIJob(name="Fern Broken Links Check", status="passed", detail="The check run succeeded.")],
            coverage="Coverage delta is unavailable. No coverage report was fetched.",
        ),
        verdict="Comment",
        justification="Docs only.",
    )
    lens = read_lens(tmp_path, _change(), None, object(), brief)
    assert lens.author == "Review lens"
    assert "RDMA-capable network" in lens.user_change
    assert "still says: The host path still uses NVLink" in lens.user_change
    assert "Documentation" in lens.signals
    assert any("#enable-rdma-transfer" in item for item in lens.test_gaps)
    assert any("does not change executable source" in item for item in lens.test_gaps)
    assert any("Fern Broken Links Check passed" in item for item in lens.test_gaps)
    assert not any("regression test" in item.lower() for item in lens.test_gaps)


def test_lens_names_a_local_test_that_mentions_the_changed_module(tmp_path):
    source = tmp_path / "apps" / "api"
    source.mkdir(parents=True)
    (source / "load_users.py").write_text("def load_users():\n    return []\n")
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_load_users.py").write_text("from apps.api.load_users import load_users\n")
    change = ChangeSummary(
        source="working",
        files=[ChangedFile(path="apps/api/load_users.py", status="modified", additions=1, deletions=0)],
        additions=1,
        patch="diff --git a/apps/api/load_users.py b/apps/api/load_users.py\n+++ b/apps/api/load_users.py\n@@ -0,0 +1,2 @@\n+def load_users():\n+    return []\n",
    )
    lens = read_lens(tmp_path, change, None, object(), None)
    assert lens.related_tests == ["tests/test_load_users.py"]
    assert "load_users" in lens.user_change
    assert lens.test_gaps[0].startswith("Existing tests mention this code")
