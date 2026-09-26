from dataclasses import dataclass
from pathlib import Path
import re
import subprocess

from .schemas import ChangeSummary, ChangedFile


class DiffError(Exception):
    pass


_RANGE = re.compile(r"[A-Za-z0-9_./^~:@{}+-]+(?:\.{2,3}[A-Za-z0-9_./^~:@{}+-]+)?")
_HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_MAX_PATCH = 200_000
_MAX_UNTRACKED_BYTES = 200_000
_STATUS = {"A": "added", "M": "modified", "D": "deleted", "T": "modified", "U": "modified"}


@dataclass(frozen=True)
class AddedLine:
    path: str
    line: int
    text: str
    in_loop: bool


def validate_commit_range(value: str) -> str:
    if value.startswith("-") or not _RANGE.fullmatch(value):
        raise DiffError("Invalid commit range")
    return value


def added_lines(patch: str) -> list[AddedLine]:
    lines, _counts = parse_unified(patch)
    return lines


def parse_unified(patch: str) -> tuple[list[AddedLine], dict[str, list[int]]]:
    added: list[AddedLine] = []
    counts: dict[str, list[int]] = {}
    path: str | None = None
    new_line = 0
    in_hunk = False
    loops: list[int] = []

    for raw in patch.splitlines():
        if raw.startswith("diff --git "):
            parsed = _split_diff_header(raw)
            path = parsed[1] if parsed else None
            in_hunk = False
            loops = []
            if path and path not in counts:
                counts[path] = [0, 0]
            continue
        if path is None:
            continue
        hunk = _HUNK.match(raw)
        if hunk:
            new_line = int(hunk.group(2))
            in_hunk = True
            loops = []
            continue
        if raw.startswith("rename to ") and not in_hunk:
            path = _retarget(path, counts, _rename_path(raw))
            continue
        if raw.startswith("+++ ") and not in_hunk:
            path = _retarget(path, counts, _destination_path(raw))
            continue
        if not in_hunk or raw.startswith("\\"):
            continue
        prefix, text = raw[:1], raw[1:]
        if prefix not in {"+", "-", " "}:
            continue
        indent = len(text) - len(text.lstrip(" "))
        if text.strip():
            while loops and indent <= loops[-1]:
                loops.pop()
        if prefix == "+":
            counts[path][0] += 1
            added.append(AddedLine(path, new_line, text, bool(loops)))
            new_line += 1
        elif prefix == "-":
            counts[path][1] += 1
        else:
            new_line += 1
        stripped = text.lstrip()
        if stripped.startswith(("for ", "while ", "for(", "while(")):
            loops.append(indent)
    return added, counts


class DiffParser:
    def parse(self, repository_path: str | None, source: str = "working", commit_range: str | None = None) -> ChangeSummary:
        if source not in {"working", "staged", "committed"}:
            raise DiffError("Unknown diff source")
        repo = Path(repository_path or ".").resolve()
        toplevel, pathspec = _git_root(repo)
        label = source
        base = ["git", "diff", "--no-ext-diff", "--no-color"]
        if source == "staged":
            base.append("--cached")
        elif source == "committed":
            revision = validate_commit_range(commit_range or "HEAD~1..HEAD")
            base.append(revision)
            label = revision
        raw = _git(toplevel, base + ["--raw", "-z"] + _pathspec(pathspec))
        patch_result = _git(toplevel, base + ["--unified=3"] + _pathspec(pathspec))
        files = _parse_raw_z(raw.stdout)
        patch = patch_result.stdout or ""
        _apply_patch_counts(files, patch)
        truncated = False
        if source == "working":
            extra, extra_patch = _untracked(toplevel, pathspec, {item.path for item in files})
            files.extend(extra)
            if extra_patch:
                patch = f"{patch}{extra_patch}"
        if len(patch) > _MAX_PATCH:
            patch = patch[:_MAX_PATCH]
            truncated = True
        return ChangeSummary(
            source=label,
            files=files,
            additions=sum(item.additions for item in files),
            deletions=sum(item.deletions for item in files),
            patch=patch,
            truncated=truncated,
        )


def _pathspec(pathspec: str | None) -> list[str]:
    return ["--", pathspec] if pathspec else []


def _git_root(repo: Path) -> tuple[Path, str | None]:
    result = _git(repo, ["git", "rev-parse", "--show-toplevel"])
    toplevel = Path(result.stdout.strip()).resolve()
    if repo == toplevel:
        return toplevel, None
    return toplevel, repo.relative_to(toplevel).as_posix()


def _git(repo: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(args, cwd=repo, capture_output=True, text=True, timeout=15)
    except subprocess.TimeoutExpired as exc:
        raise DiffError("Git command timed out") from exc
    except OSError as exc:
        raise DiffError(f"Git command failed: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "git command failed").strip()
        raise DiffError(detail)
    return result


def _parse_raw_z(blob: str) -> list[ChangedFile]:
    parts = [part for part in blob.split("\0") if part]
    files: list[ChangedFile] = []
    index = 0
    while index < len(parts):
        meta = parts[index]
        if not meta.startswith(":"):
            index += 1
            continue
        status = meta.rsplit(" ", 1)[-1]
        index += 1
        if index >= len(parts):
            break
        first = parts[index]
        index += 1
        previous = None
        path = first
        if status[:1] in {"R", "C"}:
            if index >= len(parts):
                break
            previous = first
            path = parts[index]
            index += 1
        kind = "renamed" if status[:1] == "R" else "copied" if status[:1] == "C" else _STATUS.get(status[:1], "modified")
        files.append(ChangedFile(path=path, status=kind, previous_path=previous))
    return files


def _apply_patch_counts(files: list[ChangedFile], patch: str) -> None:
    _added, counts = parse_unified(patch)
    by_path = {item.path: item for item in files}
    for path, (additions, deletions) in counts.items():
        current = by_path.get(path)
        if current is None:
            current = ChangedFile(path=path, status="modified")
            files.append(current)
            by_path[path] = current
        current.additions = additions
        current.deletions = deletions


def _untracked(toplevel: Path, pathspec: str | None, seen: set[str]) -> tuple[list[ChangedFile], str]:
    listed = _git(toplevel, ["git", "ls-files", "--others", "--exclude-standard", "-z", "--", pathspec or "."])
    files: list[ChangedFile] = []
    sections: list[str] = []
    for name in listed.stdout.split("\0"):
        if not name or name in seen:
            continue
        absolute = toplevel / name
        if not absolute.is_file():
            continue
        try:
            with absolute.open("rb") as handle:
                data = handle.read(_MAX_UNTRACKED_BYTES)
        except OSError:
            continue
        if b"\0" in data[:1024]:
            files.append(ChangedFile(path=name, status="added"))
            continue
        text = data[:_MAX_UNTRACKED_BYTES].decode("utf-8", "replace")
        files.append(ChangedFile(path=name, status="added", additions=len(text.splitlines())))
        sections.append(_synthetic_patch(name, text))
    return files, "".join(sections)


def _synthetic_patch(path: str, text: str) -> str:
    body = text.splitlines()
    header = f"diff --git {_git_token('a', path)} {_git_token('b', path)}"
    hunk = f"@@ -0,0 +1,{max(len(body), 1)} @@"
    lines = [header, "new file mode 100644", "--- /dev/null", f"+++ {_git_token('b', path)}", hunk]
    lines.extend(f"+{line}" for line in body)
    return "\n".join(lines) + "\n"


def _git_token(prefix: str, path: str) -> str:
    token = f"{prefix}/{path}"
    if any(char in token for char in ' "\\\t'):
        escaped = token.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return token


def _split_diff_header(line: str) -> tuple[str, str] | None:
    rest = line[len("diff --git ") :]
    if not rest.startswith('"') and rest.startswith("a/"):
        if (len(rest) - 5) % 2 == 0:
            half = (len(rest) - 5) // 2
            candidate = rest[2 : 2 + half]
            if rest == f"a/{candidate} b/{candidate}":
                return candidate, candidate
    left, rest = _take_token(rest)
    right, _rest = _take_token(rest)
    if not left or not right:
        return None
    return _path_from_token(left), _path_from_token(right)


def _retarget(path: str | None, counts: dict[str, list[int]], updated: str | None) -> str | None:
    if not updated or updated == path:
        return path
    if path and counts.get(path) == [0, 0]:
        del counts[path]
    if updated not in counts:
        counts[updated] = [0, 0]
    return updated


def _rename_path(raw: str) -> str:
    rest = raw[len("rename to ") :]
    if rest.startswith('"'):
        token, _remainder = _take_token(rest)
        return _path_from_token(token) if token else ""
    return rest.split("\t", 1)[0]


def _destination_path(raw: str) -> str | None:
    rest = raw[4:]
    if rest.startswith('"'):
        token, _remainder = _take_token(rest)
        path = _path_from_token(token) if token else ""
    else:
        path = rest.split("\t", 1)[0]
        if path.startswith("b/"):
            path = path[2:]
    if not path or path == "/dev/null":
        return None
    return path


def _take_token(value: str) -> tuple[str, str]:
    value = value.lstrip()
    if not value:
        return "", ""
    if value.startswith('"'):
        index = 1
        while index < len(value):
            if value[index] == "\\":
                index += 2
                continue
            if value[index] == '"':
                return value[: index + 1], value[index + 1 :]
            index += 1
        return value, ""
    token, separator, rest = value.partition(" ")
    return token, rest if separator else ""


def _path_from_token(token: str) -> str:
    if token.startswith('"') and token.endswith('"'):
        token = _unescape_git(token[1:-1])
    if token.startswith(("a/", "b/")):
        return token[2:]
    return token


def _unescape_git(value: str) -> str:
    out = bytearray()
    index = 0
    while index < len(value):
        if value[index] == "\\" and index + 1 < len(value):
            code = value[index + 1]
            simple = {"n": 10, "t": 9, "b": 8, "\\": 92, '"': 34}
            if code in simple:
                out.append(simple[code])
                index += 2
                continue
            if code in "01234567":
                end = index + 1
                while end < len(value) and end < index + 4 and value[end] in "01234567":
                    end += 1
                out.append(int(value[index + 1 : end], 8))
                index = end
                continue
        out.extend(value[index].encode("utf-8"))
        index += 1
    return out.decode("utf-8", "surrogateescape")


def without_paths(patch: str, paths: set[str]) -> str:
    if not paths or not patch:
        return patch
    parts = re.split(r"(?=^diff --git )", patch, flags=re.M)
    kept = []
    for part in parts:
        if part.startswith("diff --git "):
            header = _split_diff_header(part.splitlines()[0])
            if header and header[1] in paths:
                continue
        kept.append(part)
    return "".join(kept)


def patch_from_files(files: list[tuple[str, str]]) -> str:
    parts: list[str] = []
    for path, text in files:
        lines = text.splitlines() or [""]
        body = "\n".join(f"+{line}" for line in lines)
        parts.append(f"diff --git a/{path} b/{path}\n--- /dev/null\n+++ b/{path}\n@@ -0,0 +1,{len(lines)} @@\n{body}\n")
    return "".join(parts)


def change_from_patch(patch: str, source: str) -> ChangeSummary:
    truncated = False
    if len(patch) > _MAX_PATCH:
        patch = patch[:_MAX_PATCH]
        truncated = True
    _added, counts = parse_unified(patch)
    files = [
        ChangedFile(path=path, status="modified", additions=additions, deletions=deletions)
        for path, (additions, deletions) in counts.items()
    ]
    return ChangeSummary(
        source=source,
        files=files,
        additions=sum(item.additions for item in files),
        deletions=sum(item.deletions for item in files),
        patch=patch,
        truncated=truncated,
    )
