"""Apply LLM-proposed search/replace edits to a worktree, robustly and safely.

The model never writes unified diffs (fragile); it proposes exact search/replace
edits and the factory computes the patch with ``git diff``.  If an exact match is
missing, a whitespace-tolerant line match is attempted; every failure is reported
back to the repair loop with a hint of the closest matching text.
"""

from __future__ import annotations

import difflib
from pathlib import Path, PurePosixPath


class EditError(Exception):
    pass


def _safe_relpath(path: str, test_dir: str) -> str:
    p = PurePosixPath(path.replace("\\", "/").lstrip("./"))
    if p.is_absolute() or ".." in p.parts:
        raise EditError(f"illegal path {path!r}")
    if p.parts and p.parts[0] == test_dir:
        raise EditError(f"edits must not modify the repository test-suite ({path})")
    return str(p)


def _closest(haystack: str, needle: str) -> str:
    lines = haystack.splitlines()
    first = needle.strip().splitlines()[0].strip() if needle.strip() else ""
    best = difflib.get_close_matches(first, [l.strip() for l in lines], n=1, cutoff=0.5)
    return best[0] if best else ""


def _fuzzy_replace(text: str, search: str, replace: str) -> str | None:
    """Unique match ignoring trailing whitespace / indentation differences of lines."""
    lines = text.split("\n")
    s_lines = [l.rstrip() for l in search.strip("\n").split("\n")]
    norm = [l.rstrip() for l in lines]
    hits = [i for i in range(len(lines) - len(s_lines) + 1) if norm[i:i + len(s_lines)] == s_lines]
    if len(hits) != 1:
        stripped = [l.strip() for l in s_lines]
        hits = [i for i in range(len(lines) - len(s_lines) + 1)
                if [l.strip() for l in lines[i:i + len(s_lines)]] == stripped]
        if len(hits) != 1:
            return None
    i = hits[0]
    new = lines[:i] + replace.strip("\n").split("\n") + lines[i + len(s_lines):]
    return "\n".join(new)


def apply_edits(worktree: Path, package: dict, test_dir: str = "tests") -> list[str]:
    """Apply edits + new files. Returns a list of human-readable problems (empty = ok)."""
    problems: list[str] = []
    for i, nf in enumerate(package.get("new_files", [])):
        try:
            rel = _safe_relpath(nf["path"], test_dir)
        except EditError as exc:
            problems.append(f"new_files[{i}]: {exc}")
            continue
        target = worktree / rel
        if target.exists():
            problems.append(f"new_files[{i}]: {rel} already exists - use an edit instead")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(nf["content"].replace("\r\n", "\n"), encoding="utf-8", newline="\n")

    for i, edit in enumerate(package.get("edits", [])):
        try:
            rel = _safe_relpath(edit["path"], test_dir)
        except EditError as exc:
            problems.append(f"edits[{i}]: {exc}")
            continue
        target = worktree / rel
        if not target.exists():
            problems.append(f"edits[{i}]: file {rel} does not exist at the base commit")
            continue
        text = target.read_text(encoding="utf-8")
        search = edit["search"].replace("\r\n", "\n")
        replace = edit["replace"].replace("\r\n", "\n")
        if not search.strip():
            problems.append(f"edits[{i}] ({rel}): empty search text")
            continue
        count = text.count(search)
        if count == 1:
            text = text.replace(search, replace, 1)
        elif count > 1:
            problems.append(f"edits[{i}] ({rel}): search text matches {count} places; make it unique")
            continue
        else:
            fuzzy = _fuzzy_replace(text, search, replace)
            if fuzzy is None:
                hint = _closest(text, search)
                problems.append(
                    f"edits[{i}] ({rel}): search text not found"
                    + (f"; closest existing line: {hint!r}" if hint else "")
                    + ". Remember edits apply to the ORIGINAL base file in order."
                )
                continue
            text = fuzzy
        target.write_text(text, encoding="utf-8", newline="\n")
    return problems
