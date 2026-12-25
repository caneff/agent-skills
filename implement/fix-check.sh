#!/usr/bin/env bash
# The merge check; rules and exit codes are in fix_check.py's docstring. Used by
# pre-report-gate.sh (worker) and § The merge step 2 (controller).
# Usage: bash fix-check.sh <n> [<branch, default implement-<n>>]
exec python3 "$(dirname "${BASH_SOURCE[0]}")/fix_check.py" "$@"
