"""Run Trishul against each ref being pushed."""

from __future__ import annotations

import subprocess
import sys


ZERO = "0" * 40


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], text=True).strip()


def main() -> int:
    refs = [line.split() for line in sys.stdin.read().splitlines() if line.strip()]
    if not refs:
        # Some Git clients do not provide hook input. Reviewing the last commit
        # still gives the developer a useful safety check.
        refs = [["", git("rev-parse", "HEAD"), "", git("rev-parse", "HEAD^")]]

    for fields in refs:
        if len(fields) != 4:
            continue
        _, local_sha, _, remote_sha = fields
        if local_sha == ZERO:  # Branch deletion; there is no code to review.
            continue
        if remote_sha == ZERO:
            # For a new branch, review the commit being pushed. A developer can
            # run the CLI with a wider range when the branch contains a series.
            commit_range = f"{local_sha}^...{local_sha}"
        else:
            commit_range = f"{remote_sha}...{local_sha}"
        print(f"Trishul pre-push review: {commit_range}")
        result = subprocess.run(
            [sys.executable, "-m", "apps.api.trishul.cli", "review", "--range", commit_range],
            check=False,
        )
        if result.returncode != 0:
            return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
