#!/usr/bin/env bash
# setup-python-repo states the pre-commit hook budget it tells a repo to keep.
# all.sh: prose-check (reads setup-python-repo)
#
# Blind to: whether a model follows the prose or times the hook.
set -uo pipefail
root=$(git rev-parse --show-toplevel) || exit 1
py="$root/setup-python-repo/SKILL.md"
[ -s "$py" ] || { echo "FAIL: $py missing or empty"; exit 1; }
budget='**Hook budget: 10 seconds.**'
grep -qF "$budget" "$py" || { echo "FAIL: $py does not state '$budget'"; exit 1; }
echo "ok: setup-python-repo states its hook budget"
