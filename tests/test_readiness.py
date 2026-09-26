from apps.api.trishul.readiness import calculate_readiness
from apps.api.trishul.schemas import Finding


def test_high_finding_blocks_merge():
    finding = Finding(
        severity="high", category="security", file="auth.py", line=1,
        title="Authorization flaw", description="d", evidence="e", confidence=0.95,
    )
    score, status, reasons = calculate_readiness([finding], None, [])
    assert score == 65
    assert status == "BLOCKED"
    assert "High security finding" in reasons[0]


def test_clean_review_is_ready():
    score, status, reasons = calculate_readiness([], None, [])
    assert score == 100
    assert status == "READY TO MERGE"
    assert reasons == ["No actionable findings remain"]
