#!/usr/bin/env bash
# Contract test for block-footguns.py's `pkill -f` guard (#2626): `pkill -f`,
# and `pgrep -f` beside a `kill`, match the session's own shell and kill it.
# Run: bash flow/claude/hooks/block-footguns-pkill.test.sh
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
blocks() { # blocks <name> <command> <substring of the message>
  run "$2"
  if [ "$rc" = 2 ] && [[ "$err" == *"$3"* ]]; then echo "PASS: $1"
  else echo "FAIL: $1 — want exit 2 with '$3', got $rc: $err"; fails=1; fi
}
allows() { # allows <name> <command>
  run "$2"
  if [ "$rc" = 0 ] && [ ! -s "$tmp/out" ] && [ -z "$err" ]; then echo "PASS: $1"
  else echo "FAIL: $1 — want silent exit 0, got $rc: $err $(cat "$tmp/out")"; fails=1; fi
}

# ---- pkill -f (#2626) ----
kp="kill <pid>"
blocks "pkill -f" 'pkill -f "zb.py hunt"' "$kp"
blocks "pkill -f names the listing" 'pkill -f foo' "ps -eo pid,args"
blocks "pkill --full" 'pkill --full foo' "$kp"
blocks "pkill -f in a cluster" 'pkill -9f foo' "$kp"
blocks "pkill -f after a signal" 'pkill -TERM -f foo' "$kp"
blocks "pkill -f after a signal ending in a value letter" 'pkill -TTOU -f foo' "$kp"
blocks "pkill -f after the pattern" 'pkill foo -f' "$kp"
blocks "pkill -f after a value flag" 'pkill -u me -f foo' "$kp"
blocks "pkill -f under sudo" 'sudo pkill -f foo' "$kp"
blocks "pkill -f under timeout" 'timeout 5 pkill -f foo' "$kp"
blocks "pkill -f by path" '/usr/bin/pkill -f foo' "$kp"
blocks "pkill -f later in the command" 'cd /x && pkill -f foo; echo done' "$kp"
blocks "pkill -f in bash -c" "bash -c 'pkill -f foo'" "$kp"
blocks "pkill -f in a substitution" 'echo $(pkill -f foo)' "$kp"
blocks "pkill --fu abbreviation" 'pkill --fu foo' "$kp"
# Launchers and their option values (review C1).
for pre in 'sudo -u root' 'sudo -E' 'timeout -s KILL 5' 'setsid' 'watch -n1' 'nice -n 5' \
  'env -u X' 'nohup' 'command' 'exec' 'stdbuf -oL' 'xargs -r' 'job-run --name x --'; do
  blocks "pkill -f behind $pre" "$pre pkill -f foo" "$kp"
done
blocks "pkill -f in a heredoc fed to bash" 'bash <<EOF
pkill -f foo
EOF' "$kp"
blocks "pkill -f split by quotes" "p''kill -f foo" "$kp"
blocks "pkill -f split by a backslash" 'pk\ill -f foo' "$kp"
# pgrep -f kills the same shell when the call also kills (review P1, C2).
blocks "kill of a pgrep -f substitution" 'kill $(pgrep -f foo)' "$kp"
blocks "pgrep -f piped into xargs kill" 'pgrep -f foo | xargs kill' "$kp"
blocks "a loop over pgrep -f that kills" 'for p in $(pgrep -f foo); do kill "$p"; done' "$kp"
allows "kill beside a pgrep without -f" 'kill $(pgrep -x foo)'
allows "kill by PID" 'kill 123'
allows "a launcher running something else" 'timeout 5 grep pkill -f patterns.txt'
allows "the word after a value flag is its value" 'pkill -F -file.pid'
allows "pkill by name" 'pkill foo'
allows "pkill by parent with a signal" 'pkill -TERM -P 123'
allows "pkill -F pidfile" 'pkill -F /run/x.pid'
allows "pkill value flag holding an f" 'pkill -ufred foo'
allows "pkill -f after --" 'pkill -- -f'
allows "pgrep -f kills nothing" 'pgrep -f foo'
allows "pkill -f quoted as text" 'git commit -m "never pkill -f"'
# An escaped quote in $'...' must not hide the rest of the line (#3094).
blocks "pkill -f after an ANSI-C quoted word" "echo \$'it\\'s'; pkill -f foo" "$kp"
allows "backticks after an escaped quote in an ANSI-C word are literal" "echo \$'it\\'s \`b\`'"
blocks "pkill -f after \$\$ and a quote with an escaped quote" "echo \$\$'a\\' ; pkill -f foo #'" "$kp"
blocks "pkill -f behind eval" "eval pkill -f foo" "$kp"
allows "pkill -f in a heredoc body" 'cat > n.md <<EOF
pkill -f foo
EOF'

[ "$fails" = 0 ] && echo "ALL PASS" || { echo "FAILURES"; exit 1; }
