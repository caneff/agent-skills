#!/usr/bin/env bash
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
hook="$here/refresh-landed.sh"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

stubdir="$tmp/bin"
mkdir -p "$stubdir"
cat > "$stubdir/python3" <<STUB
#!/usr/bin/env bash
printf '%s\n' "\$@" > "$tmp/python3.args"
echo "\${RUN_TAG:-}" >> "$tmp/python3.calls"
STUB
chmod +x "$stubdir/python3"

fails=0
run() {
  local name=$1 want=$2 cmd=$3
  local out rc
  out=$(printf '%s' "$cmd" | jq -Rs '{tool_name:"Bash",tool_input:{command:.}}' \
        | RUN_TAG="$name" PATH="$stubdir:$PATH" bash "$hook" 2>&1)
  rc=$?
  if [ "$rc" != "$want" ]; then
    echo "FAIL: $name — want exit $want, got $rc"; echo "  out: $out"; fails=1; return
  fi
  echo "PASS: $name"
}

# A regression would start python3 in the background, so its absence is asserted
# only once the push below has started its own (later) call; each call is
# tagged with the run that started it.
rm -f "$tmp/python3.args" "$tmp/python3.calls"
run "non-push command allowed" 0 "git status"

run "push command allowed" 0 "git push origin main"
# The hook backgrounds the call; a loaded box can delay the start.
for _ in $(seq 100); do
  grep -qx "push command allowed" "$tmp/python3.calls" 2>/dev/null && break
  sleep 0.1
done
if [ -e "$tmp/python3.args" ] && grep -q "generate.py" "$tmp/python3.args"; then
  echo "PASS: push command invoked generate.py"
else
  echo "FAIL: push command did not invoke generate.py"; fails=1
fi
if ! grep -qx "non-push command allowed" "$tmp/python3.calls" 2>/dev/null; then
  echo "PASS: non-push command triggered no python3 call"
else
  echo "FAIL: non-push command triggered python3"; fails=1
fi

for name in "git stash push -m x" "pushd /tmp" "git log --grep=push" "echo pushing"; do
  run "no regeneration: $name" 0 "$name"
done
for name in "git -C /tmp push origin main" "cd /tmp && git push -u origin main" "git -c a=b push" \
    $'echo hi\ngit push'; do
  run "regeneration: $name" 0 "$name"
  for _ in $(seq 100); do  # poll-fallthrough: the if below fails the case when the call never arrived
    grep -qxF "regeneration: $name" "$tmp/python3.calls" 2>/dev/null && break
    sleep 0.1
  done
  if grep -qxF "regeneration: $name" "$tmp/python3.calls" 2>/dev/null; then echo "PASS: started for $name"
  else echo "FAIL: not started for $name"; fails=1; fi
done
if grep -qE '^no regeneration: ' "$tmp/python3.calls" 2>/dev/null; then
  echo "FAIL: started for $(grep -E '^no regeneration: ' "$tmp/python3.calls" | head -1)"; fails=1
else echo "PASS: the words push, pushd and stash push started nothing"; fi

# The hook runs the generate.py of the checkout it lives in: a path baked in for
# one machine would name a file that exists there and still be another checkout's.
gen="$(grep 'generate.py' "$tmp/python3.args" | head -1)"
want="$(cd "$here/../../../landed" && pwd -P)/generate.py"
if [ -n "$gen" ] && [ "$(readlink -f "$gen")" = "$want" ]; then
  echo "PASS: the hook runs this checkout's generate.py"
else
  echo "FAIL: the hook ran '$gen', want '$want'"; fails=1
fi

# A crash of generate.py is kept in ~/.claude/refresh-landed.log, not sent to
# /dev/null.
crashbin="$tmp/crashbin"; mkdir -p "$crashbin" "$tmp/crashhome"
printf '#!/usr/bin/env bash\necho "generate boom" >&2\nexit 1\n' > "$crashbin/python3"; chmod +x "$crashbin/python3"
printf '%s' "git push" | jq -Rs '{tool_name:"Bash",tool_input:{command:.}}' \
  | HOME="$tmp/crashhome" PATH="$crashbin:$PATH" bash "$hook" >/dev/null 2>&1
for _ in $(seq 100); do  # poll-fallthrough: the if below fails the case when no line arrives
  grep -q "generate boom" "$tmp/crashhome/.claude/refresh-landed.log" 2>/dev/null && break
  sleep 0.1
done
if grep -q "generate boom" "$tmp/crashhome/.claude/refresh-landed.log" 2>/dev/null; then
  echo "PASS: a generate.py crash is logged"
else
  echo "FAIL: a generate.py crash left no line in refresh-landed.log"; fails=1
fi

[ "$fails" = 0 ] && echo "ALL PASS" || { echo "FAILURES"; exit 1; }
