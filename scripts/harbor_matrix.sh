#!/usr/bin/env bash
# Run the official Innodata validation matrix on every packaged task with plain
# Harbor commands (independent of the factory code). Requires Docker + harbor 0.25.x.
#   bash scripts/harbor_matrix.sh [tasks-root]
set -uo pipefail
ROOT="${1:-tasks/click-8.5.1}"
OUT="${OUT:-jobs}"
status=0
printf "%-45s %-6s %-6s\n" TASK NOP ORACLE
for task in "${ROOT}"/*/; do
  name="$(basename "${task}")"
  for agent in nop oracle; do
    rm -rf "${OUT}/${name}/${agent}"
    harbor run -p "${task}" -a "${agent}" -k 1 -o "${OUT}/${name}/${agent}" --no-delete -y \
      > "${OUT}-${name}-${agent}.log" 2>&1 || true
  done
  nop="$(find "${OUT}/${name}/nop" -path '*verifier/reward.txt' -exec cat {} \; 2>/dev/null | tail -1)"
  ora="$(find "${OUT}/${name}/oracle" -path '*verifier/reward.txt' -exec cat {} \; 2>/dev/null | tail -1)"
  printf "%-45s %-6s %-6s\n" "${name}" "${nop:-null}" "${ora:-null}"
  [[ "${nop}" == "0.0" && "${ora}" == "1.0" ]] || status=1
done
exit ${status}
