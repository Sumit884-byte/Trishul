"""Register Trishul's evidence sources in Zetaris and check the saved join.

    python scripts/zetaris_setup.py          # run infra/zetaris/setup/*.sql
    python scripts/zetaris_setup.py --check  # count rows in each source and the join

Reads ZETARIS_REST_URL, ZETARIS_ORG_ID, and ZETARIS_API_KEY or ZETARIS_USERNAME
and ZETARIS_PASSWORD from the environment or .env. Safe to re-run: statements that fail with "already exists" are skipped.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from apps.api.trishul.evidence import CATALOG_CWE, ZetarisClient, ZetarisError, evidence_settings  # noqa: E402


SETUP = ROOT / "infra" / "zetaris" / "setup"
DEFAULTS = {
    "TRISHUL_HISTORY_JDBC_URL": "jdbc:postgresql://trishul-history:5432/trishul",
    "ZETARIS_USER_AGENT": "trishul-review",
}
# Derived from the rule mapping, so the REST table can never drift from it.
COMPUTED = {"TRISHUL_CWE_IDS": ",".join(str(cwe) for cwe in CATALOG_CWE)}
PLACEHOLDER = re.compile(r"\{\{([A-Z0-9_]+)\}\}")
CHECKS = (
    "SELECT COUNT(*) FROM trishul_history.review_findings",
    "SELECT COUNT(*) FROM trishul.cwe_weaknesses",
    "SELECT COUNT(*) FROM trishul.finding_evidence",
)


def split_statements(text: str) -> list[str]:
    """Split on semicolons outside quotes, dropping -- comments."""
    statements, buffer, quote = [], [], None
    index = 0
    while index < len(text):
        char = text[index]
        if quote:
            buffer.append(char)
            if char == quote:
                quote = None
        elif char in "'\"`":
            quote = char
            buffer.append(char)
        elif text.startswith("--", index):
            while index < len(text) and text[index] != "\n":
                index += 1
            continue
        elif char == ";":
            statements.append("".join(buffer).strip())
            buffer = []
        else:
            buffer.append(char)
        index += 1
    statements.append("".join(buffer).strip())
    return [item for item in statements if item]


def fill(statement: str) -> str:
    def value(match: re.Match[str]) -> str:
        name = match.group(1)
        found = COMPUTED.get(name) or os.environ.get(name, "").strip() or DEFAULTS.get(name)
        if not found:
            raise ZetarisError(f"Set {name} before running the setup")
        if '"' in found:
            raise ZetarisError(f"{name} must not contain double quotes")
        return found

    return PLACEHOLDER.sub(value, statement)


def client() -> ZetarisClient:
    settings = evidence_settings()
    if not settings.configured:
        raise ZetarisError("Set ZETARIS_REST_URL, and ZETARIS_API_KEY or ZETARIS_USERNAME and ZETARIS_PASSWORD")
    return ZetarisClient.from_settings(settings, timeout=600)


def setup(zetaris: ZetarisClient) -> None:
    for path in sorted(SETUP.glob("*.sql")):
        for statement in split_statements(path.read_text(encoding="utf-8")):
            first = statement.splitlines()[0]
            try:
                zetaris.run(fill(statement))
            except ZetarisError as exc:
                if "already exists" in str(exc).lower():
                    print(f"skip  {path.name}: {first}")
                    continue
                raise ZetarisError(f"{path.name}: {first}: {exc}") from exc
            print(f"ok    {path.name}: {first}")


def check(zetaris: ZetarisClient) -> None:
    for sql in CHECKS:
        _columns, rows = zetaris.run(sql, 1)
        print(f"{rows[0][0] if rows else '?':>6}  {sql}")


def main(argv: list[str]) -> int:
    try:
        zetaris = client()
        check(zetaris) if "--check" in argv else setup(zetaris)
    except ZetarisError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
