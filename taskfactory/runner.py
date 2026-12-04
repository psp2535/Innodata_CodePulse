"""Local (Docker-free) execution of the task grader.

The factory validates every task by running the *same* ``run_tests.py`` grader that
ships inside the task package, pointed at a git worktree instead of ``/app``.  The
local interpreter is a dedicated virtualenv containing exactly the task environment's
Python dependencies (pytest pinned from uv.lock + click itself for package metadata);
``PYTHONPATH=<worktree>/src`` makes the worktree's click the one under test, which is
equivalent to the editable install used in the Docker image.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from taskfactory.config import Config
from taskfactory.util import log, run, write_json, write_text

TEMPLATES = Path(__file__).resolve().parent / "templates"
GRADER_FILES = ("run_tests.py", "task_results_plugin.py")


class LocalRunner:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.venv = cfg.work_dir / "venv"

    @property
    def python(self) -> Path:
        sub = "Scripts/python.exe" if os.name == "nt" else "bin/python"
        return self.venv / sub

    def ensure_venv(self, base_worktree: Path) -> None:
        marker = self.venv / ".taskfactory-ready"
        if marker.exists():
            return
        log.info("creating local test virtualenv %s", self.venv)
        run([sys.executable, "-m", "venv", "--clear", str(self.venv)])
        run([self.python, "-m", "pip", "install", "-q", "--disable-pip-version-check",
             *self.cfg.env.local_requirements, str(base_worktree)], timeout=900)
        marker.write_text("ok", encoding="utf-8")

    # ------------------------------------------------------------------
    def stage_tests_dir(self, dest: Path, feature_tests: dict[str, str],
                        f2p: list[str], p2p: list[str]) -> Path:
        """Materialise a task ``tests/`` directory (grader + config + feature tests)."""
        if dest.exists():
            shutil.rmtree(dest)
        (dest / "feature_tests").mkdir(parents=True)
        for name in GRADER_FILES:
            write_text(dest / name, (TEMPLATES / name).read_text(encoding="utf-8"))
        write_text(dest / "test.sh", (TEMPLATES / "test.sh").read_text(encoding="utf-8"), executable=True)
        for name, content in feature_tests.items():
            write_text(dest / "feature_tests" / name, content)
        write_json(dest / "task_config.json", self.task_config(list(feature_tests)))
        write_json(dest / "fail_to_pass.json", f2p)
        write_json(dest / "pass_to_pass.json", p2p)
        return dest

    def task_config(self, feature_files: list[str]) -> dict:
        return {
            "repo": self.cfg.repo.slug,
            "base_commit": self.cfg.repo.base_commit,
            "repo_test_dir": self.cfg.repo.test_dir,
            "feature_test_files": feature_files,
            "pytest_args": self.cfg.env.pytest_args,
            "pytest_timeout_sec": self.cfg.env.pytest_timeout_sec,
        }

    def _env(self, app_dir: Path, extra: dict | None = None) -> dict:
        env = dict(os.environ)
        env.pop("PYTHONHOME", None)
        env["PYTHONPATH"] = str(app_dir / "src")
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env.update(extra or {})
        return env

    def grade(self, app_dir: Path, tests_dir: Path, log_dir: Path) -> dict:
        """Run the packaged grader against ``app_dir``; return grading + raw results."""
        if log_dir.exists():
            shutil.rmtree(log_dir)
        log_dir.mkdir(parents=True)
        env = self._env(app_dir, {"APP_DIR": str(app_dir), "TESTS_DIR": str(tests_dir),
                                  "LOG_DIR": str(log_dir)})
        try:
            proc = subprocess.run([str(self.python), str(tests_dir / "run_tests.py")], cwd=app_dir,
                                  env=env, capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=self.cfg.env.pytest_timeout_sec + 120)
        except subprocess.TimeoutExpired as exc:
            # A hung grader (or a machine that slept mid-run) fails this run only, never the factory.
            write_text(log_dir / "grader_stdout.txt", f"grader timed out after {exc.timeout}s")
            return {"reward": None, "crash": f"grader timed out after {exc.timeout}s", "tests": {}}
        write_text(log_dir / "grader_stdout.txt", proc.stdout + proc.stderr)
        grading_file = log_dir / "grading.json"
        if not grading_file.exists():
            return {"reward": None, "crash": (proc.stdout + proc.stderr)[-3000:], "tests": {}}
        grading = json.loads(grading_file.read_text(encoding="utf-8"))
        results = json.loads((log_dir / "test_results.json").read_text(encoding="utf-8")) \
            if (log_dir / "test_results.json").exists() else {"tests": {}}
        grading["tests"] = results.get("tests", {})
        grading["pytest_output_tail"] = "\n".join(
            (log_dir / "pytest_output.txt").read_text(encoding="utf-8").splitlines()[-120:]
        ) if (log_dir / "pytest_output.txt").exists() else ""
        return grading

    def run_test_file(self, app_dir: Path, rel_test_path: str, results_file: Path,
                      timeout: int = 180) -> dict:
        """Run one test file (used by mutation testing); returns {nodeid: outcome}."""
        if results_file.exists():
            results_file.unlink()
        env = self._env(app_dir, {"TASK_RESULTS_FILE": str(results_file)})
        env["PYTHONPATH"] = os.pathsep.join([str(TEMPLATES), env["PYTHONPATH"]])
        cmd = [str(self.python), "-m", "pytest", "-p", "task_results_plugin", "-p", "no:cacheprovider",
               "-q", "-x", "--tb=line", *self.cfg.env.pytest_args, rel_test_path]
        try:
            proc = subprocess.run(cmd, cwd=app_dir, env=env, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=timeout)
        except subprocess.TimeoutExpired:
            return {"__timeout__": "failed"}
        if not results_file.exists():
            return {"__crash__": proc.stdout[-500:] + proc.stderr[-500:]}
        return json.loads(results_file.read_text(encoding="utf-8")).get("tests", {})
