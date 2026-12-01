#!/usr/bin/env bash
# #2134: setup-python-repo § 5 must not run `pre-commit install`, which takes
# the pre-commit/pre-push hook slots `implement-dispatch` owns (#1641) and makes
# dispatch refuse the new repo. It must say the first dispatch installs the
# hooks, and keep `pre-commit run --all-files` as the "Done when" check.
#
# Blind to: whether a reader follows the prose; a `pre-commit install` spelled
# in another file of the skill (convert.md, templates).
set -uo pipefail
root=$(git rev-parse --show-toplevel) || exit 1
f="$root/setup-python-repo/SKILL.md"
[ -s "$f" ] || { echo "FAIL: $f missing or empty"; exit 1; }
# Any command-line mention, not a line start: `uvx pre-commit install` and
# `a && uv run pre-commit install` count. The prose "do not run `pre-commit
# install`" is backticked, so lines with a backtick are not commands.
if grep -n 'pre-commit install' "$f" | grep -v '[`]'; then
  echo "FAIL: setup-python-repo/SKILL.md still has a pre-commit install command"; exit 1
fi
grep -q 'first dispatch installs' "$f" || { echo "FAIL: SKILL.md does not say the first dispatch installs the hooks"; exit 1; }
grep -q 'pre-commit hook-impl' "$f" || { echo "FAIL: SKILL.md does not name pre-commit hook-impl"; exit 1; }
grep -q 'uv run pre-commit run --all-files' "$f" || { echo "FAIL: SKILL.md lost the Done-when check"; exit 1; }
echo "ok: setup-python-repo § 5 leaves the hook slots to dispatch"
