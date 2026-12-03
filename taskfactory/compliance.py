"""Static compliance audit of task packages against the hackathon specification.

Checks (per task):
  five components present: instruction.md, solution/, tests/, environment/, task.toml
  task.toml parses; [metadata].base_commit is the 40-char configured commit; licence recorded;
            validated with Harbor's own TaskConfig model when harbor is installed
  environment/Dockerfile builds the recorded commit and copies no tests/solution files
  solution/ has solve.sh + a non-empty patch that does not touch the repository tests
  tests/ has test.sh, fail_to_pass.json (non-empty) and pass_to_pass.json; every
         fail_to_pass id belongs to the hidden feature tests
  instruction.md does not reveal the hidden test file
  all text files use LF line endings; shell scripts start with a shebang
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

from taskfactory.config import Config


def audit_task(cfg: Config, task: Path) -> dict:
    checks: dict[str, bool] = {}
    notes: list[str] = []

    for comp in ("instruction.md", "solution", "tests", "environment", "task.toml"):
        checks[f"component:{comp}"] = (task / comp).exists()

    try:
        toml = tomllib.loads((task / "task.toml").read_text(encoding="utf-8"))
        meta = toml.get("metadata", {})
        checks["task.toml parses"] = True
        checks["metadata.base_commit is 40-char configured commit"] = (
            meta.get("base_commit") == cfg.repo.base_commit and bool(re.fullmatch(r"[0-9a-f]{40}", meta.get("base_commit", ""))))
        checks["metadata.license recorded"] = bool(meta.get("license"))
        checks["metadata.repo recorded"] = meta.get("repo") == cfg.repo.slug
    except (OSError, tomllib.TOMLDecodeError) as exc:
        checks["task.toml parses"] = False
        notes.append(str(exc))

    # Validate with Harbor's own Task model, in UTF-8 mode exactly like the Harbor CLI must run
    # (on Windows Harbor otherwise reads task files with the legacy code page).
    probe = ("import sys\ntry:\n    from harbor.models.task.task import Task\nexcept ImportError:\n"
             "    sys.exit(3)\nTask(sys.argv[1])\n")
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    proc = subprocess.run([sys.executable, "-c", probe, str(task)], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=env)
    if proc.returncode == 3:
        notes.append("harbor not installed: skipped Harbor TaskConfig validation")
    else:
        checks["Harbor TaskConfig validation"] = proc.returncode == 0
        if proc.returncode != 0:
            notes.append(f"harbor: {proc.stderr.strip().splitlines()[-1] if proc.stderr.strip() else proc.returncode}")

    checks["text files are valid UTF-8"] = True
    for p in task.rglob("*"):
        if p.is_file() and p.suffix in (".md", ".toml", ".py", ".sh", ".json", ".patch", ""):
            try:
                p.read_bytes().decode("utf-8")
            except UnicodeDecodeError:
                checks["text files are valid UTF-8"] = False
                notes.append(f"not UTF-8: {p.relative_to(task)}")

    dockerfile = (task / "environment" / "Dockerfile").read_text(encoding="utf-8") \
        if (task / "environment" / "Dockerfile").exists() else ""
    checks["Dockerfile pins base commit"] = cfg.repo.base_commit in dockerfile
    checks["Dockerfile copies no tests/solution"] = not re.search(r"(?im)^\s*(COPY|ADD)\b.*\b(tests|solution)\b", dockerfile)

    patch = (task / "solution" / "solution.patch").read_text(encoding="utf-8") \
        if (task / "solution" / "solution.patch").exists() else ""
    checks["solution/solve.sh present"] = (task / "solution" / "solve.sh").exists()
    checks["solution.patch non-empty"] = "diff --git" in patch
    checks["solution.patch leaves repo tests untouched"] = not re.search(
        rf"(?m)^\+\+\+ b/{re.escape(cfg.repo.test_dir)}/", patch)

    tests = task / "tests"
    f2p = json.loads((tests / "fail_to_pass.json").read_text(encoding="utf-8")) if (tests / "fail_to_pass.json").exists() else []
    p2p = json.loads((tests / "pass_to_pass.json").read_text(encoding="utf-8")) if (tests / "pass_to_pass.json").exists() else None
    feature_files = sorted(p.name for p in (tests / "feature_tests").glob("test_*.py")) if (tests / "feature_tests").exists() else []
    checks["tests/test.sh present"] = (tests / "test.sh").exists()
    checks["fail_to_pass.json non-empty list"] = isinstance(f2p, list) and len(f2p) > 0
    checks["pass_to_pass.json list"] = isinstance(p2p, list)
    checks["fail_to_pass ids are hidden feature tests"] = bool(f2p) and all(
        any(t.startswith(f"{cfg.repo.test_dir}/{f}::") for f in feature_files) for t in f2p)
    checks["fail_to_pass and pass_to_pass disjoint"] = not (set(f2p) & set(p2p or []))

    instruction = (task / "instruction.md").read_text(encoding="utf-8") if (task / "instruction.md").exists() else ""
    checks["instruction.md non-trivial"] = len(instruction.split()) >= 150
    checks["instruction.md hides test files"] = not any(f in instruction for f in feature_files)

    crlf = [str(p.relative_to(task)) for p in task.rglob("*") if p.is_file() and p.suffix != ".patch"
            and b"\r\n" in p.read_bytes()]
    checks["LF line endings"] = not crlf
    if crlf:
        notes.append(f"CRLF in {crlf}")
    checks["shell scripts have shebang"] = all(
        p.read_text(encoding="utf-8").startswith("#!") for p in task.rglob("*.sh"))

    return {"task": task.name, "passed": all(checks.values()), "checks": checks, "notes": notes,
            "fail_to_pass": len(f2p), "pass_to_pass": len(p2p or [])}
