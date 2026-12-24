#!/usr/bin/env bash
# A footgun_* module that fails to import must be said out loud: Claude Code reads
# a traceback as a hook that does not block.
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
fails=0

mkdir "$tmp/broken"
cp "$here"/block-footguns.py "$here"/footgun_*.py "$tmp/broken/"
printf 'raise ImportError("planted")\n' > "$tmp/broken/footgun_rg.py"
# broken <command> [mode] -> sets rc, out (stdout) and err
broken() {
  out=$(jq -nc --arg c "$1" '{tool_name:"Bash",tool_input:{command:$c}}' | python3 -I "$tmp/broken/block-footguns.py" ${2+"$2"} 2>"$tmp/err"); rc=$?
  err=$(cat "$tmp/err")
}
broken 'ls'
if [ "$rc" = 0 ] && [[ "$out" == *'"systemMessage"'*"guard did not run: ImportError: planted"* ]] && [ -z "$err" ]; then echo "PASS: broken sibling module says the guard did not run"
else echo "FAIL: broken sibling module — got $rc: $out $err"; fails=1; fi
broken 'claude --dangerously-skip-permissions'
if [ "$rc" = 2 ] && [[ "$err" == *"permission-skipping flag"* ]]; then echo "PASS: permission guard needs no sibling module"
else echo "FAIL: permission guard with a broken sibling — got $rc: $out $err"; fails=1; fi
for mode in --git-hook-bypass --starts-job-run --c-scripts; do
  broken 'ls' "$mode"
  if [ "$rc" = 1 ] && [[ "$err" == *"ImportError: planted"* ]]; then echo "PASS: $mode fails on a broken sibling module"
  else echo "FAIL: $mode with a broken sibling — got $rc: $out $err"; fails=1; fi
done

[ "$fails" = 0 ] && echo "ALL PASS" || { echo "FAILURES"; exit 1; }
