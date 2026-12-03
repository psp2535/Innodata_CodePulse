"""Tiny pytest plugin that records the outcome of every test by node id.

Loaded with ``-p task_results_plugin`` by ``run_tests.py``.  It writes a JSON file
(path taken from the ``TASK_RESULTS_FILE`` environment variable) of the form::

    {"tests": {"tests/test_x.py::test_y": "passed", ...},
     "collect_errors": ["tests/test_broken.py"], "exitstatus": 0}

Outcomes: passed, failed, error (setup/teardown failure), skipped, xfailed, xpassed.
Using exact pytest node ids avoids the ambiguity of parsing terminal or JUnit output.
"""

from __future__ import annotations

import json
import os

_RESULTS: dict[str, str] = {}
_COLLECT_ERRORS: list[str] = []


def pytest_runtest_logreport(report):  # noqa: D103 - pytest hook
    nodeid = report.nodeid
    if report.when == "call":
        if hasattr(report, "wasxfail"):
            outcome = "xfailed" if report.skipped else "xpassed"
        else:
            outcome = report.outcome
        if _RESULTS.get(nodeid) != "error":
            _RESULTS[nodeid] = outcome
    elif report.failed:
        _RESULTS[nodeid] = "error"
    elif report.when == "setup" and report.skipped:
        _RESULTS[nodeid] = "xfailed" if hasattr(report, "wasxfail") else "skipped"


def pytest_collectreport(report):  # noqa: D103 - pytest hook
    if report.failed:
        _COLLECT_ERRORS.append(report.nodeid)


def pytest_sessionfinish(session, exitstatus):  # noqa: D103 - pytest hook
    path = os.environ.get("TASK_RESULTS_FILE")
    if not path:
        return
    payload = {
        "tests": dict(sorted(_RESULTS.items())),
        "collect_errors": _COLLECT_ERRORS,
        "exitstatus": int(exitstatus),
    }
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=1)
