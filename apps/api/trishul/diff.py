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


_BRACE_SUFFIXES = frozenset({".rs", ".go", ".java", ".php", ".js", ".jsx", ".ts", ".tsx"})
_LOOP_START = re.compile(r"^(?:for|while)(?:\s|\()")


def added_lines(patch: str) -> list[AddedLine]:
    lines, _counts, _removed = parse_unified(patch)
    return lines


def removed_lines(patch: str) -> list[tuple[str, int]]:
    _added, _counts, removed = parse_unified(patch)
    return removed


def parse_unified(patch: str) -> tuple[list[AddedLine], dict[str, list[int]], list[tuple[str, int]]]:
    added: list[AddedLine] = []
    removed: list[tuple[str, int]] = []
    counts: dict[str, list[int]] = {}
    path: str | None = None
    new_line = 0
    old_line = 0
    in_hunk = False
    loops: list[int] = []
    brace_depth = 0
    loop_depths: list[int] = []
    pending_loop = False
    brace_scoped = False

    for raw in patch.splitlines():
        if raw.startswith("diff --git "):
            parsed = _split_diff_header(raw)
            path = parsed[1] if parsed else None
            in_hunk = False
            loops = []
            brace_depth, loop_depths, pending_loop = 0, [], False
            brace_scoped = Path(path).suffix.lower() in _BRACE_SUFFIXES if path else False
            if path and path not in counts:
                counts[path] = [0, 0]
            continue
        if path is None:
            continue
        hunk = _HUNK.match(raw)
        if hunk:
            old_line = int(hunk.group(1))
            new_line = int(hunk.group(2))
            in_hunk = True
            loops = []
            brace_depth, loop_depths, pending_loop = 0, [], False
            continue
        if raw.startswith("rename to ") and not in_hunk:
            path = _retarget(path, counts, _rename_path(raw))
            brace_scoped = Path(path).suffix.lower() in _BRACE_SUFFIXES if path else False
            continue
        if raw.startswith("+++ ") and not in_hunk:
            path = _retarget(path, counts, _destination_path(raw))
            brace_scoped = Path(path).suffix.lower() in _BRACE_SUFFIXES if path else False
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
            in_loop = bool(loops) or (brace_scoped and any(brace_depth >= depth for depth in loop_depths))
            added.append(AddedLine(path, new_line, text, in_loop))
            new_line += 1
        elif prefix == "-":
            counts[path][1] += 1
            removed.append((path, old_line))
            old_line += 1
        else:
            new_line += 1
            old_line += 1
        stripped = text.lstrip()
        if stripped.startswith(("for ", "while ", "for(", "while(")):
            loops.append(indent)
        if brace_scoped:
            brace_depth, loop_depths, pending_loop = _advance_braces(text, brace_depth, loop_depths, pending_loop)
    return added, counts, removed


def _advance_braces(text: str, brace_depth: int, loop_depths: list[int], pending_loop: bool) -> tuple[int, list[int], bool]:
    starts = bool(_LOOP_START.match(text.lstrip()))
    arm = pending_loop or starts
    if starts and "{" not in text:
        pending_loop = True
    for char in text:
        if char == "{":
            brace_depth += 1
            if arm:
                loop_depths.append(brace_depth)
                arm = False
                pending_loop = False
        elif char == "}":
            loop_depths[:] = [depth for depth in loop_depths if depth < brace_depth]
            brace_depth = max(0, brace_depth - 1)
    return brace_depth, loop_depths, pending_loop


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
        files = _apply_patch_counts(_parse_raw_z(raw.stdout), patch_result.stdout or "")
        patch = patch_result.stdout or ""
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


def _apply_patch_counts(files: list[ChangedFile], patch: str) -> list[ChangedFile]:
    _added, counts, _removed = parse_unified(patch)
    inferred = _statuses_from_patch(patch)
    updated: list[ChangedFile] = []
    seen: set[str] = set()
    for item in files:
        seen.add(item.path)
        pair = counts.get(item.path)
        if pair is None:
            updated.append(item)
            continue
        additions, deletions = pair
        updated.append(item.model_copy(update={"additions": additions, "deletions": deletions}))
    for path, (additions, deletions) in counts.items():
        if path in seen:
            continue
        updated.append(
            ChangedFile(
                path=path,
                status=inferred.get(path, "modified"),
                additions=additions,
                deletions=deletions,
            )
        )
    return updated


def _statuses_from_patch(patch: str) -> dict[str, str]:
    statuses: dict[str, str] = {}
    path: str | None = None
    for raw in patch.splitlines():
        if raw.startswith("diff --git "):
            parsed = _split_diff_header(raw)
            path = parsed[1] if parsed else None
            if path and path not in statuses:
                statuses[path] = "modified"
            continue
        if path is None:
            continue
        if raw.startswith("new file mode") or raw.startswith("--- /dev/null"):
            statuses[path] = "added"
        elif raw.startswith("deleted file mode") or raw.startswith("+++ /dev/null"):
            statuses[path] = "deleted"
        elif raw.startswith("rename to "):
            path = _rename_path(raw)
            statuses[path] = "renamed"
        elif raw.startswith("+++ "):
            dest = _destination_path(raw)
            if dest and dest != path:
                statuses.setdefault(dest, statuses.get(path, "modified"))
                path = dest
    return statuses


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
    _added, counts, _removed = parse_unified(patch)
    inferred = _statuses_from_patch(patch)
    files = [
        ChangedFile(path=path, status=inferred.get(path, "modified"), additions=additions, deletions=deletions)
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
