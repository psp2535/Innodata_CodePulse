"""Bridge between the GitHub Actions run and the evidence directory.

CI job logs and artifacts need repository admin rights, but check-run *annotations*
are public.  The CI steps therefore publish their machine results as annotations
(``::notice title=<kind> <task>::payload=<zlib+base64 JSON>``), and
``python -m taskfactory ci-evidence --run <id>`` fetches them anonymously and writes
them into ``evidence/`` (Linux verify, Linux calibration, official Harbor matrix).
"""

from __future__ import annotations

import base64
import json
import urllib.request
import zlib

API = "https://api.github.com/repos/{repo}"


def encode(payload: dict) -> str:
    return base64.b64encode(zlib.compress(json.dumps(payload).encode(), 9)).decode()


def annotate(kind: str, task: str, payload: dict, ok: bool, summary: str) -> None:
    level = "notice" if ok else "error"
    print(f"::{level} title={kind} {task}::{summary} payload={encode(payload)}")


def _get(url: str):
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                               "User-Agent": "click-task-factory"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode())


def fetch_run(repo: str, run_id: int) -> dict:
    base = API.format(repo=repo)
    run = _get(f"{base}/actions/runs/{run_id}")
    jobs = _get(f"{base}/actions/runs/{run_id}/jobs")["jobs"]
    results: dict[str, list[dict]] = {}
    for job in jobs:
        for ann in _get(f"{base}/check-runs/{job['id']}/annotations"):
            msg, title = ann.get("message", ""), ann.get("title", "")
            if "payload=" not in msg or " " not in title:
                continue
            kind, task = title.split(" ", 1)
            data = json.loads(zlib.decompress(base64.b64decode(msg.split("payload=", 1)[1].strip())))
            results.setdefault(kind, []).append({"task": task, **data})
    return {
        "run": {"id": run_id, "url": run["html_url"], "head_sha": run["head_sha"], "event": run["event"],
                "conclusion": run["conclusion"], "created_at": run["created_at"],
                "jobs": [{"name": j["name"], "conclusion": j["conclusion"],
                          "steps": [{"name": s["name"], "conclusion": s["conclusion"]} for s in j["steps"]]}
                         for j in jobs]},
        "results": {k: sorted(v, key=lambda r: r["task"]) for k, v in results.items()},
    }
