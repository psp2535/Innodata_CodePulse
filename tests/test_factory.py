"""Unit tests of the task factory itself (fast; no LLM, no Docker, no network).

The slow end-to-end validator test runs when TASKFACTORY_INTEGRATION=1 and the
``prepare`` stage has been executed.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))

from taskfactory.edits import apply_edits  # noqa: E402
from taskfactory.ideation import novelty_gate, select_diverse  # noqa: E402
from taskfactory.mutation import changed_lines, hunk_revert_mutants, operator_mutants  # noqa: E402
from taskfactory.profile import SymbolIndex  # noqa: E402
from taskfactory.quality import asserted_strings, static_checks  # noqa: E402


def _load_grader():
    spec = importlib.util.spec_from_file_location("run_tests", ROOT / "taskfactory" / "templates" / "run_tests.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# Grader: reward rules of the validation matrix
# ---------------------------------------------------------------------------
class TestGrade:
    grader = _load_grader()
    f2p = ["t::a", "t::b", "t::c", "t::d"]
    p2p = ["r::x", "r::y"]

    def grade(self, outcomes):
        return self.grader.grade({"tests": outcomes}, self.f2p, self.p2p)

    def test_all_pass_is_one(self):
        res = self.grade({**{t: "passed" for t in self.f2p}, "r::x": "passed", "r::y": "passed"})
        assert res["reward"] == 1.0

    def test_nop_is_zero(self):
        res = self.grade({"r::x": "passed", "r::y": "passed"})
        assert res["reward"] == 0.0
        assert len(res["fail_to_pass"]["failed"]) == 4

    def test_partial_credit_is_share_of_feature_tests(self):
        res = self.grade({"t::a": "passed", "t::b": "failed", "t::c": "passed", "t::d": "error",
                          "r::x": "passed", "r::y": "passed"})
        assert res["reward"] == 0.5

    def test_any_regression_zeroes_reward(self):
        res = self.grade({**{t: "passed" for t in self.f2p}, "r::x": "passed", "r::y": "failed"})
        assert res["reward"] == 0.0
        assert res["pass_to_pass"]["failed"] == ["r::y"]

    def test_missing_regression_counts_as_failure(self):
        res = self.grade({t: "passed" for t in self.f2p} | {"r::x": "passed"})
        assert res["reward"] == 0.0

    def test_skipped_regression_is_tolerated(self):
        res = self.grade({**{t: "passed" for t in self.f2p}, "r::x": "skipped", "r::y": "xfailed"})
        assert res["reward"] == 1.0

    def test_skipped_feature_test_does_not_count(self):
        res = self.grade({"t::a": "skipped", "t::b": "passed", "t::c": "passed", "t::d": "passed",
                          "r::x": "passed", "r::y": "passed"})
        assert res["reward"] == 0.75


# ---------------------------------------------------------------------------
# Edits
# ---------------------------------------------------------------------------
@pytest.fixture
def worktree(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "src" / "mod.py").write_text("def f():\n    return 1\n\n\ndef g():\n    return 2\n")
    return tmp_path


def test_exact_edit(worktree):
    probs = apply_edits(worktree, {"edits": [{"path": "src/mod.py", "search": "    return 1\n",
                                              "replace": "    return 10\n"}]})
    assert probs == []
    assert "return 10" in (worktree / "src" / "mod.py").read_text()


def test_whitespace_tolerant_edit(worktree):
    probs = apply_edits(worktree, {"edits": [{"path": "src/mod.py", "search": "def g():  \n  return 2",
                                              "replace": "def g():\n    return 20"}]})
    assert probs == []
    assert "return 20" in (worktree / "src" / "mod.py").read_text()


def test_ambiguous_edit_is_reported(worktree):
    probs = apply_edits(worktree, {"edits": [{"path": "src/mod.py", "search": "    return",
                                              "replace": "    yield"}]})
    assert "matches 2 places" in probs[0]


def test_missing_search_text_gives_hint(worktree):
    probs = apply_edits(worktree, {"edits": [{"path": "src/mod.py", "search": "def h():\n", "replace": ""}]})
    assert "not found" in probs[0]


@pytest.mark.parametrize("path", ["tests/test_x.py", "../outside.py", "/etc/passwd"])
def test_edits_cannot_touch_tests_or_escape(worktree, path):
    probs = apply_edits(worktree, {"edits": [{"path": path, "search": "a", "replace": "b"}]})
    assert probs


# ---------------------------------------------------------------------------
# Mutation operators
# ---------------------------------------------------------------------------
BASE = "def f(x):\n    return x\n"
NEW = ('def f(x):\n    if x > 3 and x != 7:\n        raise ValueError("too big value")\n'
       "    return x + 1\n")


def test_changed_lines_cover_new_code():
    lines, regions = changed_lines(BASE, NEW)
    assert lines == {2, 3, 4}
    assert regions


def test_operator_mutants_only_on_changed_lines_and_compile():
    import ast

    lines, _ = changed_lines(BASE, NEW)
    muts = operator_mutants("m.py", NEW, lines)
    kinds = {m.kind for m in muts}
    assert {"compare-flip", "boolop-swap", "negate-if", "remove-raise", "string-corrupt",
            "int-change", "arith-swap"} <= kinds
    for m in muts:
        ast.parse(m.new_source)
        assert m.new_source != NEW
        assert m.new_source.splitlines()[0] == "def f(x):"


def test_string_corruption_breaks_substring_assertions():
    lines, _ = changed_lines(BASE, NEW)
    m = next(m for m in operator_mutants("m.py", NEW, lines) if m.kind == "string-corrupt")
    assert "too big value" not in m.new_source


def test_equivalent_mutants_are_filtered():
    from taskfactory.mutation import Mutant, drop_equivalent

    new = ('import typing as t\n\nclass A:\n    """Doc."""\n    x: int\n\n'
           '    @t.overload\n    def f(self, a: int) -> int: ...\n\n'
           '    def f(self, a):\n        """Return a."""\n        return a\n')
    doc_only = new.replace('"""Return a."""', '"""Changed doc."""')
    no_annotation = new.replace("    x: int\n", "")
    no_overload = new.replace("    @t.overload\n    def f(self, a: int) -> int: ...\n\n", "")
    behaviour = new.replace("return a", "return None")
    muts = [Mutant("", "k", "m.py", 1, d, s) for d, s in
            [("doc", doc_only), ("ann", no_annotation), ("ovl", no_overload), ("real", behaviour)]]
    kept, dropped = drop_equivalent(muts, {"m.py": new})
    assert dropped == 3
    assert [m.description for m in kept] == ["real"]


def test_hunk_revert_restores_base_text():
    muts = hunk_revert_mutants("m.py", BASE, NEW)
    assert any(m.new_source == BASE for m in muts)


# ---------------------------------------------------------------------------
# Spec/test alignment
# ---------------------------------------------------------------------------
def test_asserted_strings_and_alignment():
    tests = 'def test_x():\n    assert "is not a valid thing." in out\n    assert x == "ok"\n'
    assert asserted_strings(tests) == ["is not a valid thing."]
    pkg = {"instruction_md": "# T\n" + "word " * 250, "test_file": {"name": "test_t.py", "content": tests}}
    probs = static_checks({"new_symbols": []}, pkg, "", "")
    assert any("alignment" in p for p in probs)
    pkg["instruction_md"] += " fails with `is not a valid thing.`"
    assert not any("alignment" in p for p in static_checks({"new_symbols": []}, pkg, "", ""))


def test_platform_dependent_parametrize_ids_are_flagged():
    from taskfactory.quality import platform_dependent_params

    src = ('import os, pytest\n'
           '@pytest.mark.parametrize("v", [os.pathsep.join(["x", "y"])])\ndef test_bad(v): pass\n'
           '@pytest.mark.parametrize("v", ["x", "y"])\ndef test_ok(v):\n    assert os.pathsep\n')
    assert platform_dependent_params(src) == ["test_bad"]


# ---------------------------------------------------------------------------
# Novelty index and diversity
# ---------------------------------------------------------------------------
class _FakeRepo:
    def __init__(self, files):
        self.files = files

    def list_files(self, ref, prefix):
        return sorted(self.files)

    def show(self, ref, rel):
        return self.files[rel]


SRC = {
    "pkg/core.py": (
        "class Parameter:\n    def __init__(self, envvar=None, **attrs):\n        self.envvar = envvar\n"
        "class Option(Parameter):\n    def __init__(self, show_envvar=False, **attrs):\n        pass\n"
        "    def get_help_record(self, ctx):\n        pass\n"
    ),
    "pkg/decorators.py": "def option(*param_decls, cls=None, **attrs):\n    pass\n",
}


def test_symbol_index_resolves_inheritance_and_decorators():
    idx = SymbolIndex.build(_FakeRepo(SRC), "HEAD", "pkg")
    assert idx.exists("parameter", "Option", "envvar")          # inherited __init__ param
    assert idx.exists("parameter", "option", "show_envvar")     # decorator forwards to Option
    assert idx.exists("class_member", "Option", "envvar")       # self.envvar in base class
    assert idx.exists("class_member", "Option", "get_help_record")
    assert not idx.exists("parameter", "option", "required_if")
    assert not idx.exists("top_level", "click", "Duration")


def test_novelty_gate_rejects_existing_symbols():
    idx = SymbolIndex.build(_FakeRepo(SRC), "HEAD", "pkg")
    cand = {"title": "Show env", "summary": "s", "public_api": [], "touched_files": ["pkg/core.py"],
            "new_symbols": [{"kind": "parameter", "owner": "option", "name": "show_envvar"}]}
    cfg = type("C", (), {"repo": type("R", (), {"source_dir": "pkg", "upstream_ref": "origin/main"})()})()
    reasons = novelty_gate(cand, cfg, idx, idx, {"upstream_unreleased": "", "recent_changes": ""}, [], set(SRC))
    assert any("already exists at the base commit" in r for r in reasons)


def test_diversity_selection_prefers_distinct_categories():
    def c(slug, cat, rules):
        return {"slug": slug, "category": cat, "summary": slug, "behaviour_rules": rules,
                "touched_files": [f"src/{cat}.py"], "difficulty": "medium"}
    cands = [c("a1", "param-type", ["x y z"]), c("a2", "param-type", ["x y z w"]),
             c("b1", "help-output", ["help text"]), c("c1", "testing-utilities", ["runner"])]
    queue = select_diverse(cands, 3, set())
    chosen = [q for q in queue if q["selected"]]
    assert len({q["category"] for q in chosen}) == len(chosen) == 3


# ---------------------------------------------------------------------------
# End-to-end validator on the hand-written fixture (slow, opt-in)
# ---------------------------------------------------------------------------
@pytest.mark.skipif(os.environ.get("TASKFACTORY_INTEGRATION") != "1", reason="set TASKFACTORY_INTEGRATION=1")
def test_validator_accepts_fixture_package():
    from percentage_package import CANDIDATE, PACKAGE

    from taskfactory.config import load_config
    from taskfactory.pipeline import Factory

    f = Factory(load_config(ROOT / "configs" / "click.toml"), "replay")
    baseline, _ = f._load_state()
    ev = f._validator(baseline).evaluate(CANDIDATE, PACKAGE, 0, run_review=False)
    assert ev.ok, ev.problems
    assert all(r["nop"] == 0.0 and r["oracle"] == 1.0 for r in ev.matrix_runs)
    assert ev.mutation["score"] >= 0.7
