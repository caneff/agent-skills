# shellcheck shell=bash
# shellcheck disable=SC2034  # the fixtures are read by the sourcing suites
# Sourced by the two suites for wrap-background-jobs.sh,
# wrap-background-jobs.test.sh and wrap-background-jobs-gate.test.sh: the two
# scratch PATHs, ok/no, fire() and the PreToolUse fixtures both read. Sets
# $here, $hook, $tmp and $fails.
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
hook="$here/wrap-background-jobs.sh"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
fails=0
ok() { echo "PASS $1"; }
no() { echo "FAIL $1"; [ $# -gt 1 ] && printf '  %s\n' "$2"; fails=1; }

# Two PATHs: one where job-run exists, one where it does not.
mkdir -p "$tmp/withjr" "$tmp/nojr"
for t in cat jq tr cut sed python3 readlink dirname; do
  p=$(command -v "$t") && { ln -sf "$p" "$tmp/withjr/$t"; ln -sf "$p" "$tmp/nojr/$t"; }
done
# `--check` is job-run's own test, so the stub hands it to the real script.
real_jr="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../bin" && pwd)/job-run"
printf '#!/bin/bash\n[ "${1-}" = --check ] && exec /bin/bash "%s" "$@"\nexit 0\n' "$real_jr" > "$tmp/withjr/job-run"; chmod +x "$tmp/withjr/job-run"

fire() { # fire <path-dir> <json> ; prints "<rc>|<stdout>"
  local out rc
  out=$(printf '%s' "$2" | PATH="$tmp/$1" "$hook" 2>/dev/null); rc=$?
  printf '%s|%s' "$rc" "$out"
}
bg='{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_use_id":"toolu_01AbCdEfGhIjKlMnOp","tool_input":{"command":"sleep 30; echo done","run_in_background":true}}'
fg='{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_use_id":"toolu_01AbCdEfGhIjKlMnOp","tool_input":{"command":"echo hi","run_in_background":false}}'
noflag='{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_use_id":"toolu_01AbCdEfGhIjKlMnOp","tool_input":{"command":"echo hi"}}'
wrapped='{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_use_id":"toolu_01AbCdEfGhIjKlMnOp","tool_input":{"command":"job-run --name mine -- sleep 30","run_in_background":true}}'
other='{"hook_event_name":"PreToolUse","tool_name":"Read","tool_use_id":"toolu_01AbCdEfGhIjKlMnOp","tool_input":{"file_path":"/tmp/x","run_in_background":true}}'
nocmd='{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_use_id":"toolu_01AbCdEfGhIjKlMnOp","tool_input":{"run_in_background":true}}'
