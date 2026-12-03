#!/usr/bin/env python3
"""Verifier for a Harbor task produced by the Click task factory.

This script is copied into every task as ``tests/run_tests.py`` and is executed by
``tests/test.sh`` inside the task container after the agent (or the oracle) has
finished.  It only uses the Python standard library plus the repository's own test
runner (pytest), so it adds no test-only dependencies to the environment.

Steps
-----
1. Restore the repository's own test-suite (``tests/``) to the base commit, so an
   agent cannot make regression tests pass by editing or deleting them
   (SWE-bench style anti-tamper reset).
2. Install the hidden feature tests next to the repository tests.
3. Run pytest *once* over the whole suite with a small result-recording plugin.
4. Grade (the Innodata validation matrix):
     * any ``pass_to_pass`` test fails          -> reward 0.0
     * otherwise                                -> passed(fail_to_pass) / len(fail_to_pass)
5. Write ``reward.txt`` plus a machine-readable ``grading.json`` to the log dir.

If this script itself crashes no reward file is written, which Harbor reports as a
null reward (an environment crash), exactly as the specification requires.

All paths default to the Harbor container layout and can be overridden through the
``APP_DIR``, ``TESTS_DIR`` and ``LOG_DIR`` environment variables; the task factory
uses that to execute this very file during local validation and mutation testing.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP_DIR = Path(os.environ.get("APP_DIR", "/app"))
TESTS_DIR = Path(os.environ.get("TESTS_DIR", str(HERE)))
LOG_DIR = Path(os.environ.get("LOG_DIR", "/logs/verifier"))

# Outcomes that count as "still passing" for regression (pass_to_pass) tests.  A
# skip is accepted because skip conditions depend on the platform, not the agent.
P2P_OK = {"passed", "skipped", "xfailed"}
# Feature (fail_to_pass) tests must genuinely pass.
F2P_OK = {"passed"}


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-c", "safe.directory=*", "-c", "core.autocrlf=false", "-C", str(APP_DIR), *args],
        capture_output=True,
        text=True,
    )


def restore_test_suite(cfg: dict) -> list[str]:
    """Reset ``tests/`` to the base commit and drop files the agent added there."""
    notes: list[str] = []
    if not (APP_DIR / ".git").exists():
        notes.append("no .git directory; skipped test-suite restore")
        return notes
    test_dir = cfg.get("repo_test_dir", "tests")
    proc = _git("checkout", "-q", cfg["base_commit"], "--", test_dir)
    if proc.returncode != 0:
        notes.append(f"git checkout of {test_dir} failed: {proc.stderr.strip()}")
    proc = _git("clean", "-fdq", "--", test_dir)
    if proc.returncode != 0:
        notes.append(f"git clean of {test_dir} failed: {proc.stderr.strip()}")
    return notes


def install_feature_tests(cfg: dict) -> list[str]:
    installed = []
    dest_dir = APP_DIR / cfg.get("repo_test_dir", "tests")
    for name in cfg["feature_test_files"]:
        src = TESTS_DIR / "feature_tests" / name
        shutil.copyfile(src, dest_dir / name)
        installed.append(name)
    return installed


def run_pytest(cfg: dict) -> tuple[dict, int, float]:
    results_file = LOG_DIR / "test_results.json"
    if results_file.exists():
        results_file.unlink()
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        p for p in [str(TESTS_DIR), env.get("PYTHONPATH", "")] if p
    )
    env["TASK_RESULTS_FILE"] = str(results_file)
    env.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "-p",
        "task_results_plugin",
        "-p",
        "no:cacheprovider",
        "--continue-on-collection-errors",
        "-q",
        "--tb=short",
        "-rfE",
        *cfg.get("pytest_args", []),
        cfg.get("repo_test_dir", "tests"),
    ]
    started = time.time()
    try:
        proc = subprocess.run(
            cmd,
            cwd=APP_DIR,
            env=env,
            capture_output=True,
            text=True,
            timeout=cfg.get("pytest_timeout_sec", 900),
        )
        output, code = proc.stdout + proc.stderr, proc.returncode
    except subprocess.TimeoutExpired as exc:
        output = f"{exc.stdout or ''}{exc.stderr or ''}\nTIMEOUT after {exc.timeout}s"
        code = -1
    duration = time.time() - started
    (LOG_DIR / "pytest_output.txt").write_text(str(output), encoding="utf-8")
    tail = "\n".join(str(output).splitlines()[-40:])
    print(tail)
    if results_file.exists():
        data = json.loads(results_file.read_text(encoding="utf-8"))
    else:
        data = {"tests": {}, "collect_errors": ["<pytest produced no results>"]}
    return data, code, duration


def grade(results: dict, f2p: list[str], p2p: list[str]) -> dict:
    outcomes: dict[str, str] = results.get("tests", {})
    f2p_status = {t: outcomes.get(t, "missing") for t in f2p}
    f2p_passed = sorted(t for t, s in f2p_status.items() if s in F2P_OK)
    f2p_failed = sorted(t for t, s in f2p_status.items() if s not in F2P_OK)
    p2p_failed = sorted(t for t in p2p if outcomes.get(t, "missing") not in P2P_OK)
    if p2p_failed:
        reward = 0.0
        reason = f"{len(p2p_failed)} regression (pass_to_pass) test(s) failed"
    elif not f2p:
        reward = 0.0
        reason = "task defines no fail_to_pass tests"
    else:
        reward = round(len(f2p_passed) / len(f2p), 4)
        reason = f"{len(f2p_passed)}/{len(f2p)} feature (fail_to_pass) tests passed"
    return {
        "reward": reward,
        "reason": reason,
        "fail_to_pass": {"total": len(f2p), "passed": f2p_passed, "failed": f2p_failed,
                         "status": f2p_status},
        "pass_to_pass": {"total": len(p2p), "failed": p2p_failed,
                         "failed_status": {t: outcomes.get(t, "missing") for t in p2p_failed}},
        "collect_errors": results.get("collect_errors", []),
    }


def main() -> int:
    cfg = json.loads((TESTS_DIR / "task_config.json").read_text(encoding="utf-8"))
    f2p = json.loads((TESTS_DIR / "fail_to_pass.json").read_text(encoding="utf-8"))
    p2p = json.loads((TESTS_DIR / "pass_to_pass.json").read_text(encoding="utf-8"))
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    notes = restore_test_suite(cfg)
    installed = install_feature_tests(cfg)
    results, exit_code, duration = run_pytest(cfg)
    grading = grade(results, f2p, p2p)
    grading.update(
        {
            "pytest_exit_code": exit_code,
            "pytest_duration_sec": round(duration, 2),
            "installed_feature_tests": installed,
            "notes": notes,
        }
    )
    (LOG_DIR / "grading.json").write_text(json.dumps(grading, indent=2), encoding="utf-8")
    (LOG_DIR / "reward.txt").write_text(f"{grading['reward']}\n", encoding="utf-8")
    print(f"REWARD={grading['reward']} ({grading['reason']})")
    for test_id in grading["pass_to_pass"]["failed"][:20]:
        print(f"  regression failed: {test_id}")
    for test_id in grading["fail_to_pass"]["failed"][:20]:
        print(f"  feature failed:    {test_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
