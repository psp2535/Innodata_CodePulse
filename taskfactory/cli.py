"""Command-line interface: ``python -m taskfactory <command>``."""

from __future__ import annotations

import argparse
import json
import logging
import os
import platform
import sys
from pathlib import Path

from taskfactory.ci import annotate
from taskfactory.config import load_config
from taskfactory.util import log, setup_logging


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="taskfactory", description="Click feature-task factory for Harbor")
    p.add_argument("--config", default="configs/click.toml")
    p.add_argument("--llm", choices=["auto", "replay", "anthropic", "claude-code"], default=None,
                   help="LLM backend (default: from config). 'replay' needs no network or API key.")
    p.add_argument("-v", "--verbose", action="store_true")
    p.add_argument("--tasks-dir", default=None, help="write task packages here (default: ./tasks)")
    p.add_argument("--evidence-dir", default=None, help="write evidence here (default: ./evidence)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("prepare", help="clone, verify base commit, local env, green baseline, repo profile")
    s = sub.add_parser("ideate", help="propose candidates + novelty gates + diversity selection")
    s.add_argument("--round", type=int, default=1)
    s = sub.add_parser("build", help="synthesize, validate, repair and package tasks")
    s.add_argument("--target", type=int, default=None)
    s.add_argument("--only", nargs="*", default=None, help="restrict to these candidate slugs")
    s = sub.add_parser("run", help="prepare + ideate + build + verify + report (full pipeline)")
    s.add_argument("--target", type=int, default=None)
    sub.add_parser("verify", help="Docker-free nop/oracle check of packaged tasks (packaged grader)")
    s = sub.add_parser("harbor", help="official Harbor nop/oracle runs (+ lint, p2p recalibration)")
    s.add_argument("--no-recalibrate", action="store_true")
    sub.add_parser("lint", help="harbor lint on every packaged task")
    sub.add_parser("render-env", help="re-render every task's environment/Dockerfile and task.toml "
                                      "authors from the config (no regeneration)")
    sub.add_parser("check", help="static compliance audit of every task against the hackathon spec")
    sub.add_parser("mutate", help="re-run mutation testing of every packaged task (no LLM)")
    s = sub.add_parser("calibrate", help="re-derive test lists on this platform and compare (evaluation platform check)")
    s.add_argument("--write", action="store_true", help="write the calibrated pass_to_pass lists back")
    s.add_argument("--from", dest="from_file", default=None,
                   help="apply a calibration JSON computed on the evaluation platform (e.g. decoded from CI)")
    s = sub.add_parser("ci-evidence", help="import Linux verify/calibration and official Harbor results of a "
                                           "GitHub Actions run into evidence/ (public API, no token)")
    s.add_argument("--run", type=int, required=True, help="GitHub Actions run id")
    s.add_argument("--repo", default="psp2535/Innodata_CodePulse", help="owner/name of the GitHub repository")
    sub.add_parser("report", help="write evidence/REPORT.md and evidence/metrics.json")
    args = p.parse_args(argv)
    on_ci = os.environ.get("GITHUB_ACTIONS") == "true"

    cfg = load_config(args.config)
    if args.tasks_dir:
        cfg.tasks_dir = Path(args.tasks_dir).resolve()
    if args.evidence_dir:
        cfg.evidence_dir = Path(args.evidence_dir).resolve()
    setup_logging(args.verbose, cfg.evidence_dir / "logs" / f"{args.cmd}.log")
    from taskfactory.pipeline import Factory  # imported after logging is configured

    f = Factory(cfg, args.llm)
    try:
        if args.cmd == "prepare":
            print(json.dumps(f.prepare(), indent=2))
        elif args.cmd == "ideate":
            q = f.ideate(args.round)
            print(json.dumps([{k: c[k] for k in ("slug", "category", "title", "selected")} for c in q], indent=2))
        elif args.cmd == "build":
            f.build(args.target, args.only)
            f.report()
        elif args.cmd == "run":
            from taskfactory import harbor

            f.prepare()
            f.build(args.target)
            verified = {r["task"]: r for r in f.verify_all()}
            f.compliance_all()
            if harbor.harbor_exe():
                f.lint_all()  # static, no Docker needed
            harbor_rows = []
            if harbor.harbor_exe() and harbor.docker_ok():
                harbor_rows = f.harbor_validate()
            else:
                log.warning("Docker/Harbor not available: skipped the official Harbor matrix "
                            "(run `python -m taskfactory harbor` on a machine with Docker)")
            print(f.report())
            from taskfactory.util import read_json

            ledger = read_json(cfg.evidence_dir / "ledger.json", [])
            target = args.target or cfg.factory.target_tasks
            ok = len(ledger) >= target and all(v["passed"] for v in verified.values()) and all(
                r["passed"] for r in harbor_rows)
            if on_ci:  # publish the end-to-end result (job logs are not public)
                for e in ledger:
                    v = verified.get(e["slug"], {})
                    annotate("replay", e["slug"], {"accepted": True, "category": e["category"], "f2p": e["f2p"],
                                                   "p2p": e["p2p"], "mutation_score": e["mutation_score"],
                                                   "attempts": e["attempts"], "nop": v.get("nop"),
                                                   "oracle": v.get("oracle"), "platform": platform.platform()},
                             bool(v.get("passed")), f"accepted f2p={e['f2p']} nop={v.get('nop')} oracle={v.get('oracle')}")
                for r in harbor_rows:
                    annotate("replay-harbor", r["task"], r, r["passed"],
                             f"nop={r['nop_reward']} oracle={r['oracle_reward']}")
            log.info("run complete: %d/%d tasks accepted, verify ok=%s, harbor ok=%s", len(ledger), target,
                     all(v["passed"] for v in verified.values()), all(r["passed"] for r in harbor_rows))
            return 0 if ok else 1
        elif args.cmd == "verify":
            res = f.verify_all()
            f.report()
            bad = [r for r in res if not r["passed"]]
            print(json.dumps(res, indent=2))
            if on_ci:
                for r in res:
                    annotate("verify", r["task"], r | {"platform": platform.platform()}, r["passed"],
                             f"nop={r['nop']} ({r['nop_reason']}) oracle={r['oracle']} ({r['oracle_reason']})")
            return 1 if bad else 0
        elif args.cmd == "harbor":
            res = f.harbor_validate(not args.no_recalibrate)
            f.report()
            print(json.dumps(res, indent=2))
            if on_ci:
                for r in res:
                    annotate("harbor", r["task"], r, r["passed"], f"nop={r['nop_reward']} oracle={r['oracle_reward']}")
            return 0 if all(r["passed"] for r in res) else 1
        elif args.cmd == "ci-evidence":
            from taskfactory.ci import fetch_run
            from taskfactory.util import write_json

            data = fetch_run(args.repo, args.run)
            write_json(cfg.evidence_dir / "ci_run.json", data["run"])
            names = {"verify": "ci_linux_verify.json", "calibrate": "ci_linux_calibration.json",
                     "harbor": "harbor_validation.json", "replay": "ci_linux_replay.json",
                     "replay-harbor": "ci_linux_replay_harbor.json"}
            for kind, rows in data["results"].items():
                if kind in names:
                    write_json(cfg.evidence_dir / names[kind], rows)
                print(f"{kind}: {len(rows)} task result(s) from run {args.run}")
            f.report()
        elif args.cmd == "lint":
            print(json.dumps(f.lint_all(), indent=2))
            f.report()
        elif args.cmd == "check":
            res = f.compliance_all()
            f.report()
            for r in res:
                bad = [k for k, ok in r["checks"].items() if not ok]
                print(f"{'PASS' if r['passed'] else 'FAIL'}  {r['task']}  ({len(r['checks'])} checks)"
                      + (f"  failed: {bad}" if bad else ""))
            return 0 if all(r["passed"] for r in res) else 1
        elif args.cmd == "calibrate" and args.from_file:
            rows = json.loads(Path(args.from_file).read_text(encoding="utf-8"))
            print(json.dumps(f.apply_calibration(rows), indent=2))
        elif args.cmd == "calibrate":
            rows = f.calibrate(args.write)
            for r in rows:
                print(f"{'OK  ' if r['ok'] else 'FAIL'} {r['task']}: f2p broken {len(r['f2p_broken_here'])}, "
                      f"p2p removed {len(r['p2p_removed'])} ({r['p2p_before']} -> {r['p2p_after']}), "
                      f"regressions {len(r['oracle_regressions_here'])}")
                if on_ci:
                    payload = {k: r[k] for k in ("f2p_broken_here", "f2p_new_here", "p2p_removed", "p2p_removed_status",
                                                 "oracle_regressions_here", "platform", "python", "ok")}
                    annotate("calibrate", r["task"], payload, r["ok"],
                             f"ok={r['ok']} f2p_broken={len(r['f2p_broken_here'])} "
                             f"p2p_removed={len(r['p2p_removed'])} regressions={len(r['oracle_regressions_here'])}")
            return 0 if all(r["ok"] for r in rows) else 1
        elif args.cmd == "mutate":
            print(json.dumps(f.remutate_all(), indent=2))
            f.report()
        elif args.cmd == "render-env":
            import re

            from taskfactory.packager import render_authors, render_dockerfile
            from taskfactory.util import write_text

            for task in f.task_dirs():
                write_text(task / "environment" / "Dockerfile", render_dockerfile(cfg))
                toml_path = task / "task.toml"
                toml_text = toml_path.read_text(encoding="utf-8")
                write_text(toml_path, re.sub(r"(?m)^authors = \[.*\]$", lambda _: render_authors(cfg), toml_text, count=1))
                print(f"rendered {task.name}: environment/Dockerfile, task.toml authors")
        elif args.cmd == "report":
            print(f.report())
    finally:
        if f.llm.usage.calls:
            log.info("LLM usage: %s", f.llm.usage.as_dict())
        logging.shutdown()  # close log files before they are scrubbed
        f.scrub_evidence()  # evidence is published: drop machine-specific absolute paths
    return 0


if __name__ == "__main__":
    sys.exit(main())
