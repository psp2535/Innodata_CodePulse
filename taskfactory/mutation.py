"""Mutation testing of the hidden feature tests.

Mutants are derived from the reference solution only (the code the task asks the
agent to write), so the score measures how well the hidden tests pin down the
specified behaviour:

* ``hunk-revert``  - undo one changed region of a source file (base text restored).
* operator mutants on lines added by the solution (AST based, source-segment
  replacement so the rest of the file is byte-identical):
  comparison flips, ``and``/``or`` swaps, negated ``if`` conditions, boolean and
  integer constant changes, string-literal corruption, ``return <x>`` -> ``return None``,
  removed ``raise`` statements and removed call statements.

A mutant is *killed* when at least one feature test fails, errors or times out.
"""

from __future__ import annotations

import ast
import difflib
import shutil
from dataclasses import dataclass
from pathlib import Path

from taskfactory.runner import LocalRunner
from taskfactory.util import log

CMP_SWAP = {
    ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.Lt: ast.GtE, ast.GtE: ast.Lt,
    ast.Gt: ast.LtE, ast.LtE: ast.Gt, ast.In: ast.NotIn, ast.NotIn: ast.In,
    ast.Is: ast.IsNot, ast.IsNot: ast.Is,
}


@dataclass
class Mutant:
    id: str
    kind: str
    path: str
    line: int
    description: str
    new_source: str
    diff: str = ""
    killed: bool | None = None
    detail: str = ""


def _offsets(src: str) -> list[int]:
    out, pos = [0], 0
    for line in src.splitlines(keepends=True):
        pos += len(line)
        out.append(pos)
    return out


def _char_index(src_lines: list[str], line_starts: list[int], lineno: int, col_bytes: int) -> int:
    line = src_lines[lineno - 1]
    col = len(line.encode("utf-8")[:col_bytes].decode("utf-8", errors="ignore"))
    return line_starts[lineno - 1] + col


def _replace_node(src: str, node: ast.AST, text: str) -> str:
    lines = src.splitlines(keepends=True)
    starts = _offsets(src)
    a = _char_index(lines, starts, node.lineno, node.col_offset)
    b = _char_index(lines, starts, node.end_lineno, node.end_col_offset)
    return src[:a] + text + src[b:]


def changed_lines(base: str, new: str) -> tuple[set[int], list[tuple[int, int, int, int]]]:
    """1-based line numbers in ``new`` that were added/changed, plus diff opcodes."""
    sm = difflib.SequenceMatcher(None, base.splitlines(), new.splitlines(), autojunk=False)
    lines: set[int] = set()
    regions = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        lines.update(range(j1 + 1, j2 + 1))
        regions.append((i1, i2, j1, j2))
    return lines, regions


def _docstring_nodes(tree: ast.AST) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant):
                ids.add(id(body[0].value))
    return ids


def operator_mutants(path: str, src: str, lines: set[int]) -> list[Mutant]:
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return []
    docstrings = _docstring_nodes(tree)
    in_fstring: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            for sub in ast.walk(node):
                in_fstring.add(id(sub))
    out: list[Mutant] = []

    def add(kind: str, node: ast.AST, text: str, desc: str) -> None:
        try:
            new_src = _replace_node(src, node, text)
            ast.parse(new_src)
        except (SyntaxError, ValueError, IndexError):
            return
        if new_src != src:
            out.append(Mutant(id="", kind=kind, path=path, line=node.lineno,
                              description=desc, new_source=new_src))

    for node in ast.walk(tree):
        if not hasattr(node, "lineno") or node.lineno not in lines or id(node) in in_fstring:
            continue
        if isinstance(node, ast.Compare):
            # flip each operator of (possibly chained) comparisons independently
            for k, op in enumerate(node.ops):
                if type(op) not in CMP_SWAP:
                    continue
                ops = list(node.ops)
                ops[k] = CMP_SWAP[type(op)]()
                new = ast.Compare(left=node.left, ops=ops, comparators=node.comparators)
                add("compare-flip", node, f"({ast.unparse(new)})", f"{ast.unparse(node)[:50]} -> {ast.unparse(new)[:50]}")
        elif isinstance(node, ast.BoolOp):
            op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
            new = ast.BoolOp(op=op, values=node.values)
            add("boolop-swap", node, f"({ast.unparse(new)})", f"and/or swapped in {ast.unparse(node)[:60]}")
        elif isinstance(node, ast.If):
            add("negate-if", node.test, f"not ({ast.unparse(node.test)})",
                f"if-condition negated: {ast.unparse(node.test)[:60]}")
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            add("remove-not", node, f"({ast.unparse(node.operand)})", f"removed `not` in {ast.unparse(node)[:60]}")
        elif isinstance(node, ast.Constant) and id(node) not in docstrings:
            v = node.value
            if isinstance(v, bool):
                add("bool-flip", node, repr(not v), f"{v!r} -> {not v!r}")
            elif isinstance(v, int) and not isinstance(v, bool):
                add("int-change", node, repr(v + 1), f"{v} -> {v + 1}")
            elif isinstance(v, str) and len(v) >= 3:
                # corrupt the middle so substring assertions on the message notice it
                mid = len(v) // 2
                add("string-corrupt", node, repr(v[:mid] + "#MUT#" + v[mid:]), f"string {v[:30]!r} corrupted")
        elif isinstance(node, ast.Return) and node.value is not None and not (
            isinstance(node.value, ast.Constant) and node.value.value is None
        ):
            add("return-none", node, "return None", f"return {ast.unparse(node.value)[:50]} -> return None")
        elif isinstance(node, ast.Raise):
            add("remove-raise", node, "pass", f"removed raise {ast.unparse(node.exc)[:50] if node.exc else ''}")
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            add("remove-call", node, "pass", f"removed call {ast.unparse(node.value)[:50]}")
        elif isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
            op = ast.Sub() if isinstance(node.op, ast.Add) else ast.Add()
            if not (isinstance(node.left, ast.Constant) and isinstance(node.left.value, str)):
                new = ast.BinOp(left=node.left, op=op, right=node.right)
                add("arith-swap", node, f"({ast.unparse(new)})", f"{ast.unparse(node)[:40]} -> {ast.unparse(new)[:40]}")
    return out


def hunk_revert_mutants(path: str, base: str, new: str) -> list[Mutant]:
    base_l, new_l = base.splitlines(keepends=True), new.splitlines(keepends=True)
    _, regions = changed_lines(base, new)
    out = []
    for i1, i2, j1, j2 in regions:
        mutated = "".join(new_l[:j1] + base_l[i1:i2] + new_l[j2:])
        try:
            ast.parse(mutated)
        except SyntaxError:
            continue
        out.append(Mutant(id="", kind="hunk-revert", path=path, line=j1 + 1,
                          description=f"reverted changed lines {j1 + 1}-{j2}", new_source=mutated))
    return out


def _is_overload(fn: ast.AST) -> bool:
    return any((isinstance(d, ast.Name) and d.id == "overload")
               or (isinstance(d, ast.Attribute) and d.attr == "overload")
               for d in getattr(fn, "decorator_list", []))


class _Normalizer(ast.NodeTransformer):
    """Drop constructs without runtime behaviour: docstrings, bare annotations,
    ``@overload`` stubs.  Two modules with equal normalized ASTs behave the same."""

    def _strip_doc(self, node):
        body = node.body
        if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
                and isinstance(body[0].value.value, str):
            node.body = body[1:] or [ast.Pass()]
        return node

    def visit_Module(self, node):
        self.generic_visit(node)
        node.body = [n for n in node.body if not _is_overload(n)]
        return self._strip_doc(node)

    def visit_ClassDef(self, node):
        self.generic_visit(node)
        node.body = [n for n in node.body if not _is_overload(n)
                     and not (isinstance(n, ast.AnnAssign) and n.value is None)] or [ast.Pass()]
        return self._strip_doc(node)

    def visit_FunctionDef(self, node):
        self.generic_visit(node)
        return self._strip_doc(node)

    visit_AsyncFunctionDef = visit_FunctionDef


def behaviour_fingerprint(src: str) -> str:
    return ast.dump(_Normalizer().visit(ast.parse(src)), include_attributes=False)


def drop_equivalent(mutants: list[Mutant], originals: dict[str, str]) -> tuple[list[Mutant], int]:
    """Remove mutants whose behaviour-relevant AST equals the unmutated solution."""
    fps = {path: behaviour_fingerprint(src) for path, src in originals.items()}
    kept = [m for m in mutants if behaviour_fingerprint(m.new_source) != fps[m.path]]
    return kept, len(mutants) - len(kept)


def _sample(mutants: list[Mutant], limit: int) -> list[Mutant]:
    """Deterministic, evenly spread sample that keeps every mutation kind represented."""
    mutants = sorted(mutants, key=lambda m: (m.path, m.line, m.kind, m.description))
    if len(mutants) <= limit:
        return mutants
    by_kind: dict[str, list[Mutant]] = {}
    for m in mutants:
        by_kind.setdefault(m.kind, []).append(m)
    queues = {kind: _spread(pool) for kind, pool in by_kind.items()}
    chosen: list[Mutant] = []
    while len(chosen) < limit and any(queues.values()):
        for kind in sorted(queues):
            if queues[kind] and len(chosen) < limit:
                chosen.append(queues[kind].pop(0))
    return sorted(chosen, key=lambda m: (m.path, m.line, m.kind))


def _spread(items: list[Mutant]) -> list[Mutant]:
    """Reorder so that any prefix is spread evenly over the original order."""
    n, order, seen, step = len(items), [], set(), len(items)
    while len(order) < n:
        for i in range(0, n, max(1, step)):
            if i not in seen:
                seen.add(i)
                order.append(items[i])
        step = max(1, step // 2)
    return order


def run_mutation_testing(runner: LocalRunner, oracle_wt: Path, base_sources: dict[str, str],
                         feature_test_name: str, feature_test_content: str, f2p: list[str],
                         work: Path, max_mutants: int, source_prefix: str) -> dict:
    """Generate mutants of the solution's source changes and run the feature tests."""
    mutants: list[Mutant] = []
    originals: dict[str, str] = {}
    for rel, base_src in sorted(base_sources.items()):
        if not rel.startswith(source_prefix) or not rel.endswith(".py"):
            continue
        new_src = (oracle_wt / rel).read_text(encoding="utf-8")
        if new_src == base_src:
            continue
        originals[rel] = new_src
        lines, _ = changed_lines(base_src, new_src)
        mutants += hunk_revert_mutants(rel, base_src, new_src)
        mutants += operator_mutants(rel, new_src, lines)
    generated = len(mutants)
    mutants, equivalent = drop_equivalent(mutants, originals)
    selected = _sample(mutants, max_mutants)
    for n, m in enumerate(selected, 1):
        m.id = f"M{n:02d}"

    test_rel = f"tests/{feature_test_name}"
    (oracle_wt / test_rel).write_text(feature_test_content, encoding="utf-8", newline="\n")
    results_file = work / "mutant_results.json"
    work.mkdir(parents=True, exist_ok=True)
    f2p_set = set(f2p)

    # Sanity: the unmutated solution must pass every feature test in this mode.
    clean = runner.run_test_file(oracle_wt, test_rel, results_file)
    clean_ok = all(clean.get(t) == "passed" for t in f2p) and not any(
        v in ("failed", "error") for v in clean.values())

    for m in selected:
        target = oracle_wt / m.path
        original = target.read_text(encoding="utf-8")
        m.diff = "".join(difflib.unified_diff(
            original.splitlines(keepends=True), m.new_source.splitlines(keepends=True),
            fromfile=f"a/{m.path}", tofile=f"b/{m.path}", n=1))[:1500]
        try:
            target.write_text(m.new_source, encoding="utf-8", newline="\n")
            outcome = runner.run_test_file(oracle_wt, test_rel, results_file)
        finally:
            target.write_text(original, encoding="utf-8", newline="\n")
        bad = [t for t, v in outcome.items() if v in ("failed", "error")]
        missing = [t for t in f2p_set if t not in outcome]
        m.killed = bool(bad or missing or "__timeout__" in outcome or "__crash__" in outcome)
        m.detail = ", ".join(sorted(bad)[:3]) or ("timeout" if "__timeout__" in outcome else "")
        log.debug("mutant %s %s %s: %s", m.id, m.kind, m.description, "killed" if m.killed else "SURVIVED")

    (oracle_wt / test_rel).unlink(missing_ok=True)
    shutil.rmtree(oracle_wt / "tests" / "__pycache__", ignore_errors=True)
    killed = sum(1 for m in selected if m.killed)
    total = len(selected)
    by_kind: dict[str, dict[str, int]] = {}
    for m in selected:
        k = by_kind.setdefault(m.kind, {"total": 0, "killed": 0})
        k["total"] += 1
        k["killed"] += int(bool(m.killed))
    return {
        "generated": generated,
        "equivalent_filtered": equivalent,
        "evaluated": total,
        "killed": killed,
        "survived": total - killed,
        "score": round(killed / total, 3) if total else None,
        "clean_run_ok": clean_ok,
        "by_kind": by_kind,
        "mutants": [
            {"id": m.id, "kind": m.kind, "path": m.path, "line": m.line, "description": m.description,
             "killed": m.killed, "killed_by": m.detail, "diff": m.diff}
            for m in selected
        ],
    }
