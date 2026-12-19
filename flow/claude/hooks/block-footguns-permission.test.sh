#!/usr/bin/env bash
# Contract test for block-footguns.py's permission-skipping guard (#2714):
# a Bash command holding a permission-skipping flag is refused.
# Run: bash flow/claude/hooks/block-footguns-permission.test.sh
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
hook="$here/block-footguns.py"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
fails=0

# run <command> -> sets rc and err
run() {
  printf '%s' "$1" | jq -Rs '{tool_name:"Bash",tool_input:{command:.}}' > "$tmp/in.json"
  err=$(timeout 10 python3 -I "$hook" < "$tmp/in.json" 2>&1 >"$tmp/out"); rc=$?
}
blocks() { # blocks <name> <command>
  run "$2"
  if [ "$rc" = 2 ] && [[ "$err" == *"permission-skipping flag"* ]]; then echo "PASS: $1"
  else echo "FAIL: $1 — want exit 2 naming the permission-skipping flag, got $rc: $err"; fails=1; fi
}
allows() { # allows <name> <command>
  run "$2"
  if [ "$rc" = 0 ] && [ ! -s "$tmp/out" ] && [ -z "$err" ]; then echo "PASS: $1"
  else echo "FAIL: $1 — want silent exit 0, got $rc: $err $(cat "$tmp/out")"; fails=1; fi
}

blocks "the skip flag" 'claude -p hi --dangerously-skip-permissions'
blocks "the bypass mode" 'claude --permission-mode bypassPermissions -p hi'
blocks "the bypass mode with =" 'claude --permission-mode=bypassPermissions'
blocks "the bypass mode, quoted" 'claude --permission-mode "bypassPermissions"'
blocks "the bypass mode across a continuation" 'claude --permission-mode \
  bypassPermissions'
blocks "the skip flag in bash -c" "bash -c 'agy --dangerously-skip-permissions'"
blocks "the skip flag in a python heredoc" 'python3 - <<EOF
subprocess.run(["claude", "--dangerously-skip-permissions"])
EOF'
blocks "the bypass mode as argv list items" 'python3 -c "run([\"claude\", \"--permission-mode\", \"bypassPermissions\"])"'
blocks "the bypass mode, escaped quotes" 'bash -c "claude --permission-mode \"bypassPermissions\" -p hi"'
blocks "the bypass mode in --settings JSON" "claude --settings '{\"permissions\":{\"defaultMode\":\"bypassPermissions\"}}'"
allows "auto mode" 'claude -p --permission-mode auto hi'
allows "the word alone" 'git grep -n bypassPermissions'
allows "a command with neither" 'ls -l'

[ "$fails" = 0 ] && echo "ALL PASS" || { echo "FAILURES"; exit 1; }
