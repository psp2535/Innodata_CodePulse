#!/bin/bash
# Oracle solution: apply the reference implementation patch to the repository.
# The patch was produced by the task factory with `git diff` against the base commit
# and validated (nop = 0.0, oracle = 1.0, mutation testing) before packaging.
set -euo pipefail

cd /app
PATCH=/solution/solution.patch

if git -c safe.directory='*' apply --check "${PATCH}" 2>/dev/null; then
  git -c safe.directory='*' apply "${PATCH}"
else
  echo "git apply --check failed; falling back to patch(1)" >&2
  patch -p1 --forward --batch < "${PATCH}"
fi

echo "Reference solution applied:"
git -c safe.directory='*' status --short
