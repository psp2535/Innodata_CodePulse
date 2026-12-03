"""Validation of one synthesized task package (all gates, in cost order).

  G1 structure      test file name valid & new; edits apply; solution changes library source
  G2 matrix         run the packaged grader on base (nop) and base+solution (oracle):
                      fail_to_pass = feature tests failing on base and passing with the solution
                      pass_to_pass = every test passing at the base commit (+ feature tests that
                                     pass on both sides, i.e. backward-compatibility checks)
                    every feature test must pass with the solution, no regression may fail,
                    at least ``min_fail_to_pass`` discriminating tests
  G3 stability      the final package is graded again (fresh grader run per side):
                    nop must give 0.0, oracle 1.0, ``flake_runs`` times
  G4 alignment      deterministic spec/test consistency and leak checks (quality.static_checks)
  G5 mutation       mutation score of the feature tests >= ``min_mutation_score``
  G6 review         LLM review with Harbor-rubric criteria (blocking subset)

Every failing gate produces concrete, machine-generated feedback for the repair loop.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from taskfactory.config import Config
from taskfactory.edits import apply_edits
from taskfactory.gitrepo import Repo, diff_against_base
from taskfactory.llm import LLMClient
from taskfactory.mutation import run_mutation_testing
from taskfactory.quality import llm_review, static_checks, static_warnings
from taskfactory.runner import LocalRunner
from taskfactory.synthesis import sanitize
from taskfactory.util import Timer, log

P2P_OK = {"passed", "skipped", "xfailed"}
TEST_NAME = re.compile(r"^test_[a-z0-9_]+\.py$")


@dataclass
class Evaluation:
    ok: bool = False
    stage: str = ""
    problems: list[str] = field(default_factory=list)
    solution_patch: str = ""
    f2p: list[str] = field(default_factory=list)
    p2p: list[str] = field(default_factory=list)
    feature_p2p: list[str] = field(default_factory=list)
    matrix_runs: list[dict] = field(default_factory=list)
    mutation: dict = field(default_factory=dict)
    review: dict = field(default_factory=dict)
    alignment: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    seconds: float = 0.0

    def summary(self) -> dict:
        return {
            "ok": self.ok, "stage": self.stage, "problems": self.problems,
            "f2p": len(self.f2p), "p2p": len(self.p2p), "feature_p2p": self.feature_p2p,
            "matrix_runs": self.matrix_runs,
            "mutation_score": self.mutation.get("score"),
            "review_passed": self.review.get("passed"),
            "warnings": self.warnings,
            "seconds": self.seconds,
        }


def failure_sections(pytest_output: str, test_ids: list[str], limit: int = 2500) -> str:
    """Extract pytest's failure report sections for the given node ids."""
    sections = re.split(r"(?m)^_{3,} (.+?) _{3,}$", pytest_output)
    by_name = {sections[i].strip(): sections[i + 1] for i in range(1, len(sections) - 1, 2)}
    out = []
    for tid in test_ids[:6]:
        short = tid.split("::", 1)[-1].replace("::", ".")
        body = by_name.get(short) or by_name.get(tid.split("::")[-1]) or ""
        out.append(f"--- {tid}\n{body.strip()[:limit] or '(no traceback captured)'}")
    return "\n".join(out)


class Validator:
    def __init__(self, cfg: Config, repo: Repo, runner: LocalRunner, llm: LLMClient,
                 baseline_pass: list[str], known_text: str, existing_tests: set[str]):
        self.cfg = cfg
        self.repo = repo
        self.runner = runner
        self.llm = llm
        self.baseline_pass = baseline_pass
        self.known_text = known_text
        self.existing_tests = existing_tests

    # ------------------------------------------------------------------
    def evaluate(self, cand: dict, package: dict, attempt: int, run_review: bool = True) -> Evaluation:
        t = Timer()
        ev = Evaluation()
        try:
            self._evaluate(cand, package, attempt, ev, run_review)
        finally:
            ev.seconds = t.elapsed
        return ev

    def _fail(self, ev: Evaluation, stage: str, problems: list[str]) -> Evaluation:
        ev.ok, ev.stage, ev.problems = False, stage, problems
        log.info("  gate %-10s FAILED: %s", stage, " | ".join(p[:160] for p in problems[:4]))
        return ev

    def _evaluate(self, cand: dict, package: dict, attempt: int, ev: Evaluation, run_review: bool) -> None:
        cfg, slug = self.cfg, cand["slug"]
        work = cfg.work_dir / "runs" / slug / f"a{attempt}"
        name = package["test_file"]["name"]
        content = package["test_file"]["content"]

        # G1 structure ------------------------------------------------
        problems = []
        if not TEST_NAME.match(name):
            problems.append(f"test file name {name!r} must match test_<snake_case>.py")
        if name in self.existing_tests:
            problems.append(f"test file name {name!r} collides with an existing test module")
        oracle_wt = self.repo.worktree(f"{slug}/oracle")
        problems += apply_edits(oracle_wt, package, cfg.repo.test_dir)
        if problems:
            self._fail(ev, "structure", problems)
            return
        ev.solution_patch = diff_against_base(oracle_wt, cfg.repo.base_commit,
                                              exclude=[f"{cfg.repo.test_dir}/**"])
        if f"b/{cfg.repo.source_dir}/" not in ev.solution_patch:
            self._fail(ev, "structure", ["the reference solution does not change the library source"])
            return
        try:
            compile_errors = [rel for rel in _changed_py(ev.solution_patch)
                              if not _compiles(oracle_wt / rel)]
        except OSError:
            compile_errors = []
        if compile_errors:
            self._fail(ev, "structure", [f"reference solution has a syntax error in {', '.join(compile_errors)}"])
            return

        # G2 matrix ---------------------------------------------------
        nop_wt = self.repo.worktree(f"{slug}/nop")
        stage = self.runner.stage_tests_dir(work / "probe_tests", {name: content}, [], [])
        nop = self.runner.grade(nop_wt, stage, work / "logs" / "probe_nop")
        oracle = self.runner.grade(oracle_wt, stage, work / "logs" / "probe_oracle")
        paths = [str(oracle_wt), str(nop_wt), str(work)]
        if oracle.get("reward") is None or nop.get("reward") is None:
            crash = oracle.get("crash") or nop.get("crash")
            self._fail(ev, "matrix", [f"grader crashed: {sanitize(str(crash), paths)[-1500:]}"])
            return
        prefix = f"{cfg.repo.test_dir}/{name}::"
        feature_ids = sorted(tid for tid in set(nop["tests"]) | set(oracle["tests"]) if tid.startswith(prefix))
        out_oracle = (work / "logs" / "probe_oracle" / "pytest_output.txt").read_text(encoding="utf-8")
        if not feature_ids:
            self._fail(ev, "matrix", [
                "no feature tests were collected; pytest output:\n" + sanitize(out_oracle[-2500:], paths)])
            return
        o, n = oracle["tests"], nop["tests"]
        ev.f2p = [tid for tid in feature_ids if o.get(tid) == "passed" and n.get(tid) != "passed"]
        ev.feature_p2p = [tid for tid in feature_ids if o.get(tid) == "passed" and n.get(tid) == "passed"]
        oracle_fail = [tid for tid in feature_ids if o.get(tid) != "passed"]
        regressions = [tid for tid in self.baseline_pass if o.get(tid, "missing") not in P2P_OK]
        if oracle_fail:
            problems.append(
                f"{len(oracle_fail)} hidden test(s) FAIL with the reference implementation "
                f"(fix the implementation or the test so they agree with the spec):\n"
                + sanitize(failure_sections(out_oracle, oracle_fail), paths))
        if regressions:
            problems.append(
                f"the reference implementation breaks {len(regressions)} existing test(s) "
                f"(existing behaviour must stay the default): {regressions[:8]}\n"
                + sanitize(failure_sections(out_oracle, regressions), paths))
        if len(ev.f2p) < cfg.factory.min_fail_to_pass:
            problems.append(
                f"only {len(ev.f2p)} hidden tests fail on the base commit and pass with the solution; "
                f"at least {cfg.factory.min_fail_to_pass} discriminating tests are required")
        if len(ev.feature_p2p) > max(3, len(feature_ids) // 3):
            problems.append(
                f"{len(ev.feature_p2p)} hidden tests already pass WITHOUT the feature, so they do not test it: "
                f"{[x.split('::', 1)[1] for x in ev.feature_p2p][:8]}")
        if problems:
            self._fail(ev, "matrix", problems)
            return
        ev.p2p = sorted(set(self.baseline_pass) | set(ev.feature_p2p))

        # G3 stability: the final grader configuration, repeated ---------------
        final = self.runner.stage_tests_dir(work / "final_tests", {name: content}, ev.f2p, ev.p2p)
        for i in range(max(1, cfg.factory.flake_runs)):
            r_nop = self.runner.grade(nop_wt, final, work / "logs" / f"nop_{i}")
            r_or = self.runner.grade(oracle_wt, final, work / "logs" / f"oracle_{i}")
            ev.matrix_runs.append({"run": i, "nop": r_nop.get("reward"), "oracle": r_or.get("reward"),
                                   "nop_reason": r_nop.get("reason"), "oracle_reason": r_or.get("reason")})
            if r_nop.get("reward") != 0.0 or r_or.get("reward") != 1.0:
                self._fail(ev, "stability", [
                    f"validation matrix unstable on run {i}: nop={r_nop.get('reward')} "
                    f"({r_nop.get('reason')}), oracle={r_or.get('reward')} ({r_or.get('reason')}). "
                    "Remove nondeterminism (ordering, time, environment, global state leaks between tests)."])
                return

        # G4 alignment -------------------------------------------------
        ev.alignment = static_checks(cand, package, ev.solution_patch, self.known_text)
        ev.warnings = static_warnings(package)
        for w in ev.warnings:
            log.warning("  %s: %s", slug, w)
        if ev.alignment:
            self._fail(ev, "alignment", ev.alignment)
            return

        # G5 mutation --------------------------------------------------
        base_sources = {rel: (self.repo.show(cfg.repo.base_commit, rel) or "")
                        for rel in _changed_py(ev.solution_patch)}
        ev.mutation = run_mutation_testing(
            self.runner, oracle_wt, base_sources, name, content, ev.f2p, work / "mutation",
            cfg.factory.max_mutants, cfg.repo.source_dir)
        score = ev.mutation.get("score") or 0.0
        log.info("  mutation score %s (%s/%s)", score, ev.mutation["killed"], ev.mutation["evaluated"])
        if score < cfg.factory.min_mutation_score:
            survivors = [m for m in ev.mutation["mutants"] if not m["killed"]][:6]
            detail = "\n".join(f"- {m['id']} {m['kind']} at {m['path']}:{m['line']}: {m['description']}\n"
                               f"{m['diff']}" for m in survivors)
            self._fail(ev, "mutation", [
                f"mutation score {score} < {cfg.factory.min_mutation_score}: the hidden tests do not detect "
                "these deliberately broken implementations. Add precise assertions for the specified "
                "behaviour they break (only if that behaviour is in the spec; otherwise specify it):\n" + detail])
            return

        # G6 review ----------------------------------------------------
        if run_review:
            ev.review = llm_review(self.llm, f"judge-{slug}-a{attempt}", package, ev.solution_patch)
            if not ev.review["passed"]:
                self._fail(ev, "review", [
                    f"reviewer failed criteria {ev.review['blocking_failures']}: " + "; ".join(ev.review["required_fixes"])])
                return
        ev.ok, ev.stage = True, "accepted"


def _changed_py(patch: str) -> list[str]:
    return sorted({m.group(1) for m in re.finditer(r"(?m)^\+\+\+ b/(\S+\.py)$", patch)})


def _compiles(path: Path) -> bool:
    try:
        compile(path.read_text(encoding="utf-8"), str(path), "exec")
        return True
    except SyntaxError:
        return False
