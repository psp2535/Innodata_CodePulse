"""Harbor integration: the official validation matrix, lint, and p2p recalibration.

* ``harbor run -p <task> -a nop|oracle -k 1 -o <out> --no-delete -y`` exactly as the
  hackathon specification prescribes; the reward is read from the trial's
  ``verifier/reward.txt`` and the grader's ``grading.json`` next to it.
* ``harbor lint --json`` static checks.
* Recalibration: ``pass_to_pass`` is computed locally; if the nop run inside the Linux
  container shows a regression test that fails *at the base commit* (an
  environment-specific test), it is by definition not a pass_to_pass test there.  The
  factory removes such tests from ``tests/pass_to_pass.json``, records the change in
  the evidence, and re-runs both checks.  Feature tests are never touched.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from taskfactory.util import log, read_json, write_json, write_text


def harbor_exe() -> str | None:
    return shutil.which("harbor")


def docker_ok() -> bool:
    if not shutil.which("docker"):
        return False
    proc = subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"], capture_output=True, text=True)
    return proc.returncode == 0


def _env() -> dict:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


def run_agent(task_dir: Path, agent: str, out_dir: Path, timeout: int = 3600) -> dict:
    exe = harbor_exe()
    if not exe:
        raise RuntimeError("harbor is not on PATH: pip install \"harbor==0.25.*\"")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    cmd = [exe, "run", "-p", str(task_dir), "-a", agent, "-k", "1", "-o", str(out_dir), "--no-delete", "-y"]
    started = time.time()
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, env=_env())
    seconds = round(time.time() - started, 1)
    write_text(out_dir / "harbor_stdout.txt", proc.stdout + "\n" + proc.stderr)
    reward_files = sorted(out_dir.rglob("verifier/reward.txt"), key=lambda p: p.stat().st_mtime)
    reward, grading = None, None
    if reward_files:
        try:
            reward = float(reward_files[-1].read_text().strip())
        except ValueError:
            reward = None
        grading = read_json(reward_files[-1].parent / "grading.json")
    return {"agent": agent, "command": " ".join(cmd), "returncode": proc.returncode, "reward": reward,
            "seconds": seconds, "grading": grading, "trial_dir": str(reward_files[-1].parent.parent) if reward_files else None,
            "stdout_tail": (proc.stdout + proc.stderr)[-2000:]}


def lint(task_dir: Path) -> dict:
    exe = harbor_exe()
    if not exe:
        return {"available": False}
    proc = subprocess.run([exe, "lint", "--json", str(task_dir)], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=_env())
    try:
        findings = json.loads(proc.stdout or "[]")
    except json.JSONDecodeError:
        findings = [{"rule": "unparsed", "message": proc.stdout[-500:] + proc.stderr[-500:]}]
    return {"available": True, "returncode": proc.returncode, "findings": findings}


def validate_task(task_dir: Path, evidence_dir: Path, jobs_root: Path, recalibrate: bool = True) -> dict:
    """Run nop + oracle through Harbor; recalibrate pass_to_pass once if needed."""
    evidence_dir.mkdir(parents=True, exist_ok=True)
    report: dict = {"task": task_dir.name, "lint": lint(task_dir), "runs": [], "recalibrated": []}
    for round_no in range(2):
        nop = run_agent(task_dir, "nop", jobs_root / task_dir.name / f"nop-{round_no}")
        oracle = run_agent(task_dir, "oracle", jobs_root / task_dir.name / f"oracle-{round_no}")
        report["runs"].append({"round": round_no, "nop": nop, "oracle": oracle})
        log.info("harbor %s round %d: nop=%s oracle=%s", task_dir.name, round_no, nop["reward"], oracle["reward"])
        if nop["reward"] == 0.0 and oracle["reward"] == 1.0:
            break
        env_failures = (nop.get("grading") or {}).get("pass_to_pass", {}).get("failed", [])
        if not (recalibrate and round_no == 0 and env_failures and oracle["reward"] != 1.0):
            break
        p2p_file = task_dir / "tests" / "pass_to_pass.json"
        p2p = read_json(p2p_file, [])
        removed = [t for t in env_failures if t in p2p]
        write_json(p2p_file, [t for t in p2p if t not in set(removed)])
        report["recalibrated"] = removed
        log.warning("recalibrated %s: removed %d environment-specific p2p tests", task_dir.name, len(removed))
    final = report["runs"][-1]
    report["nop_reward"] = final["nop"]["reward"]
    report["oracle_reward"] = final["oracle"]["reward"]
    report["passed"] = final["nop"]["reward"] == 0.0 and final["oracle"]["reward"] == 1.0
    write_json(evidence_dir / "harbor_validation.json", report)
    return report
