"""End-to-end orchestration of the task factory.

prepare  -> clone, verify the base commit, build the local test env, record the
            baseline (every test must pass), profile the repo, index symbols
ideate   -> propose candidates, novelty gates, diversity selection
build    -> for each selected candidate: synthesize, validate (G1-G6), repair up to
            N rounds, package, verify the package; continues with backup candidates
            and new ideation rounds until the target number of tasks is accepted
verify   -> re-run the validation matrix on packaged tasks from their files alone
harbor   -> the official Harbor nop/oracle runs (+ lint, recalibration)
report   -> evidence/REPORT.md + evidence/metrics.json
"""

from __future__ import annotations

import datetime as _dt
import platform
import shutil
from pathlib import Path

from taskfactory import harbor
from taskfactory.config import Config
from taskfactory.gitrepo import Repo, apply_patch
from taskfactory.ideation import diversity_matrix, novelty_gate, propose, select_diverse
from taskfactory.llm import LLMClient, LLMError
from taskfactory.packager import write_package
from taskfactory.profile import SymbolIndex, build_profile
from taskfactory.report import write_report
from taskfactory.runner import LocalRunner
from taskfactory.synthesis import existing_test_names, repair, synthesize
from taskfactory.util import Timer, log, read_json, write_json, write_text
from taskfactory.validation import Validator


class Factory:
    def __init__(self, cfg: Config, llm_backend: str | None = None):
        self.cfg = cfg
        self.repo = Repo(cfg)
        self.runner = LocalRunner(cfg)
        self.llm = LLMClient(cfg, llm_backend)
        self.state = cfg.work_dir / "state"
        self.ev = cfg.evidence_dir

    # ------------------------------------------------------------------ prepare
    def prepare(self) -> dict:
        t = Timer()
        self.repo.ensure_clone()
        base_info = self.repo.verify_base_commit()
        base_wt = self.repo.worktree("baseline")
        self.runner.ensure_venv(base_wt)
        stage = self.runner.stage_tests_dir(self.state / "baseline_tests", {}, [], [])
        grading = self.runner.grade(base_wt, stage, self.state / "baseline_logs")
        tests = grading.get("tests", {})
        counts: dict[str, int] = {}
        for outcome in tests.values():
            counts[outcome] = counts.get(outcome, 0) + 1
        failing = sorted(tid for tid, o in tests.items() if o in ("failed", "error"))
        if failing or grading.get("collect_errors"):
            raise RuntimeError(f"base commit is not green: {failing[:10]} {grading.get('collect_errors')}")
        passing = sorted(tid for tid, o in tests.items() if o == "passed")
        baseline = {"passing": passing, "counts": counts, "pytest_seconds": grading.get("pytest_duration_sec"),
                    "platform": platform.platform(), "python": platform.python_version()}
        write_json(self.state / "baseline.json", baseline)
        profile = build_profile(self.repo, self.cfg)
        write_json(self.state / "profile.json", profile)
        info = {**base_info, "baseline_counts": counts, "baseline_pytest_seconds": baseline["pytest_seconds"],
                "local_platform": baseline["platform"], "local_python": baseline["python"],
                "prepare_seconds": t.elapsed}
        write_json(self.ev / "base_commit.json", info)
        log.info("baseline green: %s (%.1fs)", counts, baseline["pytest_seconds"] or 0)
        return info

    def _load_state(self) -> tuple[dict, dict]:
        baseline = read_json(self.state / "baseline.json")
        profile = read_json(self.state / "profile.json")
        if not baseline or not profile:
            raise RuntimeError("run `python -m taskfactory prepare` first")
        return baseline, profile

    # ------------------------------------------------------------------ ideate
    def ideate(self, round_no: int = 1) -> list[dict]:
        _, profile = self._load_state()
        ledger = read_json(self.ev / "ledger.json", [])
        base_idx = SymbolIndex.build(self.repo, self.cfg.repo.base_commit, self.cfg.repo.source_dir)
        up_idx = SymbolIndex.build(self.repo, self.cfg.repo.upstream_ref, self.cfg.repo.source_dir)
        base_files = set(self.repo.list_files(self.cfg.repo.base_commit, self.cfg.repo.source_dir))
        cands = propose(self.llm, self.cfg, profile, ledger, round_no)
        for c in cands:
            c["rejections"] = novelty_gate(c, self.cfg, base_idx, up_idx, profile, ledger, base_files)
            c["novel"] = not c["rejections"]
        novel = [c for c in cands if c["novel"]]
        need = self.cfg.factory.target_tasks - len(ledger)
        queue = select_diverse(novel, need, {t["category"] for t in ledger})
        all_rounds = read_json(self.ev / "candidates.json", {})
        all_rounds[f"round_{round_no}"] = {"proposed": len(cands), "novel": len(novel),
                                           "candidates": cands, "queue": [c["slug"] for c in queue]}
        write_json(self.ev / "candidates.json", all_rounds)
        log.info("ideation round %d: %d proposed, %d novel, queue=%s", round_no, len(cands), len(novel),
                 [f"{c['slug']}({c['category']})" for c in queue])
        return queue

    # ------------------------------------------------------------------ build
    def _validator(self, baseline: dict) -> Validator:
        base = self.cfg.repo.base_commit
        known = []
        for rel in self.repo.list_files(base, self.cfg.repo.source_dir) + self.repo.list_files(base, self.cfg.repo.test_dir):
            if rel.endswith(".py"):
                known.append(self.repo.show(base, rel) or "")
        return Validator(self.cfg, self.repo, self.runner, self.llm, baseline["passing"],
                         "\n".join(known), existing_test_names(self.cfg, self.repo))

    def build_candidate(self, cand: dict, validator: Validator) -> dict:
        slug = cand["slug"]
        t = Timer()
        log.info("=== building %s [%s] %s", slug, cand["category"], cand["title"])
        history = []
        package = synthesize(self.llm, self.cfg, self.repo, cand)
        ev = None
        for attempt in range(self.cfg.factory.max_repair_rounds + 1):
            ev = validator.evaluate(cand, package, attempt)
            history.append({"attempt": attempt, **ev.summary()})
            if ev.ok:
                break
            if attempt == self.cfg.factory.max_repair_rounds:
                break
            log.info("  repairing %s (attempt %d, failed gate %s)", slug, attempt + 1, ev.stage)
            package = repair(self.llm, self.cfg, self.repo, cand, package, ev.solution_patch,
                             ev.problems, attempt + 1)
        task_ev = self.ev / "tasks" / slug
        write_json(task_ev / "attempts.json", history)
        result = {"slug": slug, "accepted": bool(ev and ev.ok), "attempts": len(history),
                  "failed_stage": None if ev and ev.ok else ev.stage, "seconds": t.elapsed}
        if not (ev and ev.ok):
            log.warning("rejected %s after %d attempts (last gate: %s)", slug, len(history), ev.stage)
            write_json(task_ev / "rejected_package.json", package)
            return result

        write_json(task_ev / "mutation.json", ev.mutation)
        write_json(task_ev / "review.json", ev.review)
        write_json(task_ev / "accepted_package.json", {"candidate": cand, "package": package})
        meta = {"f2p": ev.f2p, "p2p": ev.p2p, "solution_patch": ev.solution_patch, "mutation": ev.mutation,
                "difficulty": ev.review.get("difficulty"), "model": self.cfg.llm.model,
                "attempts": len(history), "local_matrix": {"nop": 0.0, "oracle": 1.0}}
        out = write_package(self.cfg, self.runner, cand, package, meta)
        verification = self.verify_package(out)
        meta["local_matrix"] = {"nop": verification["nop"], "oracle": verification["oracle"]}
        out = write_package(self.cfg, self.runner, cand, package, meta)  # README with verified numbers
        write_json(task_ev / "package_verification.json", verification)
        if not verification["passed"]:
            log.error("packaged task %s failed verification: %s", slug, verification)
            result["accepted"] = False
            result["failed_stage"] = "package-verification"
            shutil.rmtree(out, ignore_errors=True)
            return result
        entry = {k: cand[k] for k in ("slug", "title", "category", "summary", "public_api", "touched_files",
                                      "behaviour_rules", "interactions", "difficulty", "motivation", "new_symbols")}
        entry.update({"task_dir": str(out.relative_to(self.cfg.tasks_dir.parent)).replace("\\", "/"),
                      "f2p": len(ev.f2p), "p2p": len(ev.p2p), "feature_p2p": len(ev.feature_p2p),
                      "mutation_score": ev.mutation.get("score"),
                      "mutants": f"{ev.mutation.get('killed')}/{ev.mutation.get('evaluated')}",
                      "review": {"difficulty": ev.review.get("difficulty"),
                                 "non_blocking_failures": ev.review.get("non_blocking_failures", [])},
                      "attempts": len(history), "build_seconds": t.elapsed,
                      "solution_lines_added": sum(1 for l in ev.solution_patch.splitlines()
                                                  if l.startswith("+") and not l.startswith("+++")),
                      "local_matrix": meta["local_matrix"]})
        ledger = [x for x in read_json(self.ev / "ledger.json", []) if x["slug"] != slug] + [entry]
        write_json(self.ev / "ledger.json", ledger)
        result.update(entry)
        log.info("ACCEPTED %s: f2p=%d p2p=%d mutation=%s attempts=%d (%.0fs)", slug, len(ev.f2p), len(ev.p2p),
                 ev.mutation.get("score"), len(history), t.elapsed)
        return result

    def build(self, target: int | None = None, only: list[str] | None = None) -> list[dict]:
        baseline, _ = self._load_state()
        validator = self._validator(baseline)
        target = target or self.cfg.factory.target_tasks
        results = read_json(self.ev / "build_results.json", [])
        for round_no in range(1, self.cfg.factory.max_rounds + 1):
            ledger = read_json(self.ev / "ledger.json", [])
            if len(ledger) >= target:
                break
            queue = self._queue(round_no)
            if only:
                queue = [c for c in queue if c["slug"] in only]
            tried = {r["slug"] for r in results}
            for cand in queue:
                ledger = read_json(self.ev / "ledger.json", [])
                if len(ledger) >= target:
                    break
                if cand["slug"] in tried or cand["category"] in {t["category"] for t in ledger}:
                    continue
                try:
                    res = self.build_candidate(cand, validator)
                except (LLMError, RuntimeError, OSError) as exc:
                    # one broken candidate must not stop the factory: record and move on
                    log.error("candidate %s aborted: %s", cand["slug"], str(exc)[:500])
                    res = {"slug": cand["slug"], "accepted": False, "attempts": 0,
                           "failed_stage": "error", "error": str(exc)[:2000]}
                results = [r for r in results if r["slug"] != cand["slug"]] + [res]
                write_json(self.ev / "build_results.json", results)
            if only:
                break
        return results

    def _queue(self, round_no: int) -> list[dict]:
        rounds = read_json(self.ev / "candidates.json", {})
        key = f"round_{round_no}"
        if key in rounds:
            by_slug = {c["slug"]: c for c in rounds[key]["candidates"]}
            return [by_slug[s] for s in rounds[key]["queue"]]
        return self.ideate(round_no)

    # ------------------------------------------------------------------ verify
    def verify_package(self, task_dir: Path) -> dict:
        """Harbor-equivalent nop/oracle run using only the files of the package."""
        slug = task_dir.name
        tests = task_dir / "tests"
        logs = self.cfg.work_dir / "verify" / slug
        nop_wt = self.repo.worktree(f"verify/{slug}/nop")
        r_nop = self.runner.grade(nop_wt, tests, logs / "nop")
        or_wt = self.repo.worktree(f"verify/{slug}/oracle")
        apply_patch(or_wt, task_dir / "solution" / "solution.patch")
        r_or = self.runner.grade(or_wt, tests, logs / "oracle")
        task_ev = self.ev / "tasks" / slug
        task_ev.mkdir(parents=True, exist_ok=True)
        for side in ("nop", "oracle"):
            for fname in ("grading.json", "pytest_output.txt"):
                src = logs / side / fname
                if src.exists():
                    text = src.read_text(encoding="utf-8")
                    for p in (str(nop_wt), str(or_wt), str(tests)):
                        text = text.replace(p, "/app" if "worktrees" in p else "/tests")
                    write_text(task_ev / f"local_{side}_{fname}", text.replace("\\\\", "/"))
        self.repo.remove_worktree(nop_wt)
        self.repo.remove_worktree(or_wt)
        return {"task": slug, "nop": r_nop.get("reward"), "oracle": r_or.get("reward"),
                "nop_reason": r_nop.get("reason"), "oracle_reason": r_or.get("reason"),
                "nop_pytest_seconds": r_nop.get("pytest_duration_sec"),
                "oracle_pytest_seconds": r_or.get("pytest_duration_sec"),
                "passed": r_nop.get("reward") == 0.0 and r_or.get("reward") == 1.0}

    def verify_all(self) -> list[dict]:
        out = []
        for task in self.task_dirs():
            (self.ev / "tasks" / task.name).mkdir(parents=True, exist_ok=True)
            v = self.verify_package(task)
            write_json(self.ev / "tasks" / task.name / "package_verification.json", v)
            log.info("verify %s: nop=%s oracle=%s", task.name, v["nop"], v["oracle"])
            out.append(v)
        write_json(self.ev / "local_validation.json", out)
        return out

    def task_dirs(self) -> list[Path]:
        root = self.cfg.tasks_dir / f"{self.cfg.repo.name}-{self.cfg.repo.base_ref}"
        return sorted(p for p in root.iterdir() if (p / "task.toml").exists()) if root.exists() else []

    # ------------------------------------------------------------------ calibrate
    def calibrate(self, write: bool = False) -> list[dict]:
        """Re-derive fail_to_pass / pass_to_pass in the *current* environment and compare.

        Test ids and outcomes can depend on the platform (parametrisation over os.sep,
        Windows-only cases, skip conditions).  A task generated on one platform is
        calibrated on the evaluation platform (Linux, like the Harbor image):
          * pass_to_pass keeps only tests that pass at the base commit here as well
            (a test that does not exist or does not pass at base here is, by definition,
            not pass_to_pass in this environment);
          * every fail_to_pass test must still fail on base and pass with the solution
            here, and the solution must not regress any test here - otherwise the task is
            reported as broken on this platform (never silently "fixed").
        With ``write`` the calibrated pass_to_pass list is written back to the package.
        """
        import re

        from taskfactory.validation import P2P_OK

        rows = []
        for task in self.task_dirs():
            slug = task.name
            tests = task / "tests"
            cfg_t = read_json(tests / "task_config.json")
            name = cfg_t["feature_test_files"][0]
            f2p_old = read_json(tests / "fail_to_pass.json", [])
            p2p_old = read_json(tests / "pass_to_pass.json", [])
            content = (tests / "feature_tests" / name).read_text(encoding="utf-8")
            work = self.cfg.work_dir / "calibrate" / slug
            probe = self.runner.stage_tests_dir(work / "probe", {name: content}, [], [])
            nop_wt = self.repo.worktree(f"calibrate/{slug}/nop")
            or_wt = self.repo.worktree(f"calibrate/{slug}/oracle")
            apply_patch(or_wt, task / "solution" / "solution.patch")
            n = self.runner.grade(nop_wt, probe, work / "nop").get("tests", {})
            o = self.runner.grade(or_wt, probe, work / "oracle").get("tests", {})
            self.repo.remove_worktree(nop_wt)
            self.repo.remove_worktree(or_wt)
            prefix = f"{self.cfg.repo.test_dir}/{name}::"
            feature = sorted(t for t in set(n) | set(o) if t.startswith(prefix))
            f2p_here = {t for t in feature if o.get(t) == "passed" and n.get(t) != "passed"}
            fp2p_here = {t for t in feature if o.get(t) == "passed" and n.get(t) == "passed"}
            base_pass = {t for t, v in n.items() if not t.startswith(prefix) and v == "passed"}
            p2p_here = base_pass | fp2p_here
            p2p_new = sorted(set(p2p_old) & p2p_here)
            row = {
                "task": slug,
                "platform": platform.platform(), "python": platform.python_version(),
                "f2p_broken_here": sorted(set(f2p_old) - f2p_here),
                "f2p_new_here": sorted(f2p_here - set(f2p_old)),
                "p2p_removed": sorted(set(p2p_old) - p2p_here),
                "p2p_removed_status": {t: n.get(t, "missing") for t in sorted(set(p2p_old) - p2p_here)},
                # every test that passes at base on this platform (including tests that only
                # run here) must still pass with the solution
                "oracle_regressions_here": sorted(t for t in p2p_here if o.get(t, "missing") not in P2P_OK),
                "p2p_before": len(p2p_old), "p2p_after": len(p2p_new),
            }
            row["ok"] = not row["f2p_broken_here"] and not row["oracle_regressions_here"]
            if write and row["ok"] and row["p2p_removed"]:
                write_json(tests / "pass_to_pass.json", p2p_new)
                toml_path = task / "task.toml"
                write_text(toml_path, re.sub(r"(?m)^pass_to_pass_count = .*$", f"pass_to_pass_count = {len(p2p_new)}",
                                             toml_path.read_text(encoding="utf-8")))
            rows.append(row)
            log.info("calibrate %s: ok=%s f2p_broken=%d p2p_removed=%d regressions=%d", slug, row["ok"],
                     len(row["f2p_broken_here"]), len(row["p2p_removed"]), len(row["oracle_regressions_here"]))
        write_json(self.ev / "calibration.json", rows)
        return rows

    def apply_calibration(self, rows: list[dict]) -> list[dict]:
        """Apply a calibration computed on the evaluation platform (e.g. decoded from CI).

        * pass_to_pass ids that do not pass at the base commit there are removed;
        * a fail_to_pass id may be *renamed* only when its test function has the same
          number of ids there that fail on base and pass with the solution (a
          parametrize id that embeds a platform value such as ``os.pathsep``);
        * anything else (a feature test that really fails there, a regression caused by
          the solution) is refused - that needs a real fix, not calibration.
        """
        import re
        from collections import Counter

        def func(test_id: str) -> str:
            return test_id.split("[", 1)[0]

        applied = []
        by_task = {r["task"]: r for r in rows}
        ledger = read_json(self.ev / "ledger.json", [])
        for task in self.task_dirs():
            r = by_task.get(task.name)
            if r is None:
                continue
            broken, renamed = r["f2p_broken_here"], r.get("f2p_new_here", [])
            if r["oracle_regressions_here"] or Counter(map(func, broken)) != Counter(map(func, renamed)):
                raise RuntimeError(f"{task.name}: broken on the evaluation platform; needs a real fix, not calibration")
            tests = task / "tests"
            f2p = read_json(tests / "fail_to_pass.json", [])
            f2p_new = sorted((set(f2p) - set(broken)) | set(renamed))
            p2p = read_json(tests / "pass_to_pass.json", [])
            p2p_new = [t for t in p2p if t not in set(r["p2p_removed"])]
            write_json(tests / "fail_to_pass.json", f2p_new)
            write_json(tests / "pass_to_pass.json", p2p_new)
            toml_path = task / "task.toml"
            toml = toml_path.read_text(encoding="utf-8")
            toml = re.sub(r"(?m)^fail_to_pass_count = .*$", f"fail_to_pass_count = {len(f2p_new)}", toml)
            toml = re.sub(r"(?m)^pass_to_pass_count = .*$", f"pass_to_pass_count = {len(p2p_new)}", toml)
            toml = re.sub(r'(?m)^calibrated_platform = .*\n', "", toml)
            toml = re.sub(r"(?m)^(pass_to_pass_count = .*)$",
                          lambda m: m.group(1) + f'\ncalibrated_platform = "{r.get("platform", "")}"', toml, count=1)
            write_text(toml_path, toml)
            readme = task / "README.md"
            text = readme.read_text(encoding="utf-8")
            text = re.sub(r"(?m)^\| fail_to_pass tests \|.*$", f"| fail_to_pass tests | {len(f2p_new)} |", text)
            text = re.sub(r"(?m)^\| pass_to_pass tests \|.*$",
                          f"| pass_to_pass tests | {len(p2p_new)} (calibrated on Linux) |", text)
            write_text(readme, text)
            for entry in ledger:
                if entry["slug"] == task.name:
                    entry["f2p"], entry["p2p"] = len(f2p_new), len(p2p_new)
            applied.append({"task": task.name, "platform": r.get("platform"), "python": r.get("python"),
                            "p2p_removed": len(p2p) - len(p2p_new), "p2p_after": len(p2p_new),
                            "f2p_renamed": [[b, n] for b, n in zip(sorted(broken), sorted(renamed))]})
            log.info("calibrated %s for %s: -%d p2p, %d f2p renamed", task.name, r.get("platform"),
                     len(p2p) - len(p2p_new), len(broken))
        write_json(self.ev / "ledger.json", ledger)
        write_json(self.ev / "calibration_applied.json", applied)
        return applied

    # ------------------------------------------------------------------ harbor
    def harbor_validate(self, recalibrate: bool = True) -> list[dict]:
        if not harbor.harbor_exe():
            raise RuntimeError('harbor not found: pip install "harbor==0.25.*"')
        if not harbor.docker_ok():
            raise RuntimeError("Docker is not running; Harbor executes every task inside Docker")
        reports = []
        for task in self.task_dirs():
            rep = harbor.validate_task(task, self.ev / "tasks" / task.name, self.cfg.work_dir / "harbor-jobs",
                                       recalibrate)
            reports.append({k: rep[k] for k in ("task", "nop_reward", "oracle_reward", "passed", "recalibrated")}
                           | {"lint_findings": [f.get("rule") for f in rep["lint"].get("findings", [])]})
        write_json(self.ev / "harbor_validation.json", reports)
        return reports

    def lint_all(self) -> list[dict]:
        out = []
        for task in self.task_dirs():
            res = harbor.lint(task)
            out.append({"task": task.name, **res})
        write_json(self.ev / "harbor_lint.json", out)
        return out

    def remutate_all(self) -> list[dict]:
        """Re-run mutation testing for every packaged task, from the package files only."""
        import re

        from taskfactory.mutation import run_mutation_testing
        from taskfactory.validation import _changed_py

        ledger = read_json(self.ev / "ledger.json", [])
        by_slug = {t["slug"]: t for t in ledger}
        out = []
        for task in self.task_dirs():
            slug = task.name
            wt = self.repo.worktree(f"mutate/{slug}")
            apply_patch(wt, task / "solution" / "solution.patch")
            patch = (task / "solution" / "solution.patch").read_text(encoding="utf-8")
            feature = next((task / "tests" / "feature_tests").glob("test_*.py"))
            f2p = read_json(task / "tests" / "fail_to_pass.json", [])
            base_sources = {rel: self.repo.show(self.cfg.repo.base_commit, rel) or "" for rel in _changed_py(patch)}
            mut = run_mutation_testing(self.runner, wt, base_sources, feature.name,
                                       feature.read_text(encoding="utf-8"), f2p, self.cfg.work_dir / "mutate" / slug,
                                       self.cfg.factory.max_mutants, self.cfg.repo.source_dir)
            self.repo.remove_worktree(wt)
            write_json(self.ev / "tasks" / slug / "mutation.json", mut)
            score = mut["score"] if mut["score"] is not None else 0.0
            if slug in by_slug:
                by_slug[slug]["mutation_score"] = mut["score"]
                by_slug[slug]["mutants"] = f"{mut['killed']}/{mut['evaluated']}"
            toml_path = task / "task.toml"
            write_text(toml_path, re.sub(r"(?m)^mutation_score = .*$", f"mutation_score = {score}",
                                         toml_path.read_text(encoding="utf-8")))
            readme = task / "README.md"
            write_text(readme, re.sub(r"(?m)^\| Mutation score \|.*$",
                                      f"| Mutation score | {mut['killed']}/{mut['evaluated']} = {mut['score']} "
                                      f"({mut['equivalent_filtered']} equivalent mutants filtered) |",
                                      readme.read_text(encoding="utf-8")))
            log.info("mutation %s: %s/%s = %s (%d equivalent filtered)", slug, mut["killed"], mut["evaluated"],
                     mut["score"], mut["equivalent_filtered"])
            out.append({"task": slug, **{k: mut[k] for k in ("generated", "equivalent_filtered", "evaluated",
                                                             "killed", "score")}})
        write_json(self.ev / "ledger.json", list(by_slug.values()))
        write_json(self.ev / "mutation_summary.json", out)
        return out

    def compliance_all(self) -> list[dict]:
        from taskfactory.compliance import audit_task

        out = [audit_task(self.cfg, task) for task in self.task_dirs()]
        write_json(self.ev / "compliance.json", out)
        return out

    # ------------------------------------------------------------------ report
    def report(self) -> Path:
        usage = self.llm.usage.as_dict()
        runs = read_json(self.ev / "llm_usage.json", [])
        if usage["calls"]:
            runs.append({"at": _dt.datetime.now().isoformat(timespec="seconds"),
                         "backend": self.llm.backend, **usage})
            write_json(self.ev / "llm_usage.json", runs)
        ledger = read_json(self.ev / "ledger.json", [])
        write_json(self.ev / "diversity.json", diversity_matrix(ledger) if ledger else {})
        return write_report(self.cfg, self.ev)

    def scrub_evidence(self) -> None:
        """Replace machine-specific absolute paths in evidence files (they get published)."""
        from taskfactory.config import PROJECT_ROOT

        roots = [str(self.cfg.work_dir.parent), str(PROJECT_ROOT), str(Path.home())]
        subs = []
        for r, new in zip(roots, (".", ".", "~")):
            for variant in {r, r.replace("\\", "/"), r.replace("\\", "\\\\")}:
                subs.append((variant, new))
        subs.sort(key=lambda s: len(s[0]), reverse=True)
        for p in self.ev.rglob("*"):
            if p.is_file() and p.suffix in (".json", ".md", ".log", ".txt"):
                text = p.read_text(encoding="utf-8", errors="replace")
                new_text = text
                for old, new in subs:
                    new_text = new_text.replace(old, new)
                if new_text != text:
                    write_text(p, new_text)
