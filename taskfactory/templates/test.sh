#!/bin/bash
# Harbor verifier entrypoint for a Click task-factory task.
#
# All grading logic lives in run_tests.py (standard library only) so that the task
# factory executes the *identical* grader during local validation and mutation
# testing.  The reward is written to /logs/verifier/reward.txt:
#   any pass_to_pass (regression) test fails -> 0.0
#   otherwise                                 -> share of fail_to_pass tests passing
# If the grader crashes no reward file is written and Harbor reports a null reward.
set -uo pipefail

mkdir -p /logs/verifier
cd /app

python3 /tests/run_tests.py
status=$?

if [ ! -s /logs/verifier/reward.txt ]; then
  echo "verifier crashed before writing a reward (exit ${status})" >&2
  exit 1
fi
exit 0
