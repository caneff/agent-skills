#!/bin/bash
# Registered as `bash <path>` on purpose: `python3 <path>` exits 2 on a missing
# script, which blocks every Bash call. A .sh is also what install-check.sh checks.
py="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/block-footguns.py"
if [ ! -r "$py" ] || ! command -v python3 >/dev/null 2>&1; then
  printf '%s\n' '{"systemMessage": "block-footguns.sh: guard did not run: block-footguns.py is missing beside it, or python3 is not on PATH."}'
  exit 0
fi
exec python3 -I "$py"
