"""Capture real terminal sessions of the task factory for the demo video.

Every command is executed for real; stdout+stderr are recorded in order. Evidence
written by these runs goes to a scratch directory so the committed evidence/ is not
modified. Absolute paths are replaced by ``~`` before the text is stored.

    python demo/capture.py            # writes demo/build/captures.json
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "demo" / "build"
SCRATCH_EV = BUILD / "evidence-scratch"

# (key, command shown in the video, real argv)
SESSIONS = [
    ("prepare", "python -m taskfactory prepare",
     [sys.executable, "-m", "taskfactory", "--evidence-dir", str(SCRATCH_EV), "prepare"]),
    ("ideate", "python -m taskfactory --llm replay ideate --round 1",
     [sys.executable, "-m", "taskfactory", "--llm", "replay", "--evidence-dir", str(SCRATCH_EV), "ideate", "--round", "1"]),
    ("unittests", "python -m pytest tests -v",
     [sys.executable, "-m", "pytest", "tests", "-v", "--no-header", "-p", "no:cacheprovider"]),
    ("check", "python -m taskfactory check",
     [sys.executable, "-m", "taskfactory", "--evidence-dir", str(SCRATCH_EV), "check"]),
    ("ci_evidence", "python -m taskfactory ci-evidence --run 47093440068",
     [sys.executable, "-m", "taskfactory", "--evidence-dir", str(SCRATCH_EV), "ci-evidence", "--run", "47093440068"]),
]


def sanitize(text: str) -> str:
    for p in sorted({str(ROOT), str(ROOT).replace("\\", "/"), str(Path.home()), str(Path.home()).replace("\\", "/")},
                    key=len, reverse=True):
        text = text.replace(p, "~" if p.startswith(str(Path.home())) and p not in (str(ROOT),) else "~/task-factory")
    return text


REPO_URL = "https://github.com/psp2535/Innodata_CodePulse"
RUN_URL = f"{REPO_URL}/actions/runs/47093440068"
# (file, window size, url, crops: {name: (left, top, right, bottom)})
SHOTS = [
    ("run_tall.png", "1680,3400", RUN_URL,
     {"crop_run_summary.png": (0, 0, 1680, 640), "crop_run_harbor.png": (340, 1810, 1680, 2240)}),
    ("repo_tall.png", "1680,4200", REPO_URL, {"crop_readme_results.png": (225, 1000, 1140, 2050)}),
]


def capture_shots() -> None:
    """Screenshots of the public repository and Actions run with headless Chrome/Edge."""
    import shutil as _sh

    from PIL import Image

    candidates = [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                  r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                  _sh.which("google-chrome") or "", _sh.which("chromium") or ""]
    browser = next((c for c in candidates if c and Path(c).exists()), None)
    if not browser:
        print("no Chrome/Edge found: skipped screenshots")
        return
    shots = BUILD / "shots"
    shots.mkdir(parents=True, exist_ok=True)
    for name, size, url, crops in SHOTS:
        subprocess.run([browser, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                        f"--window-size={size}", "--virtual-time-budget=10000", f"--screenshot={shots / name}", url],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
        im = Image.open(shots / name)
        for crop_name, box in crops.items():
            im.crop(box).save(shots / crop_name)
        print(f"screenshot {name} -> {', '.join(crops)}")


def main() -> int:
    BUILD.mkdir(parents=True, exist_ok=True)
    capture_shots()
    SCRATCH_EV.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    out = {}
    for key, shown, argv in SESSIONS:
        t = time.time()
        proc = subprocess.run(argv, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, encoding="utf-8", errors="replace")
        out[key] = {"command": shown, "output": sanitize(proc.stdout), "exit": proc.returncode,
                    "seconds": round(time.time() - t, 1)}
        print(f"{key}: exit {proc.returncode}, {len(proc.stdout.splitlines())} lines, {out[key]['seconds']}s")
    (BUILD / "captures.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
