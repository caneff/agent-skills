#!/usr/bin/env bash
# Contract test for worker-send-refuse.sh: a synthetic PreToolUse event for a
# SendMessage on stdin, a synthetic transcript, a scratch HOME and a stubbed
# `resolve-controller` on PATH -> a deny naming the resolved session, or no
# output at all (allowed). Runs offline; no real session is touched.
# Run: bash flow/claude/hooks/worker-send-refuse.test.sh
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
hook="$here/worker-send-refuse.sh"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
stubdir="$tmp/bin" home="$tmp/home" work="$tmp/work"
mkdir -p "$stubdir" "$home" "$work"
# The stub records each call as `<cwd>|<args>`, prints $STUB_OUT and exits
# $STUB_RC.
cat > "$stubdir/resolve-controller" <<STUB
#!/usr/bin/env bash
echo "\$PWD|\$*" >> "$tmp/resolve.called"
[ -n "\${STUB_OUT:-}" ] && printf '%s\n' "\$STUB_OUT"
exit "\${STUB_RC:-0}"
STUB
chmod +x "$stubdir/resolve-controller"
log="$home/.claude/worker-send-refusals.log"

brief='<command-message>implement</command-message>\n<command-name>/implement</command-name>\n<command-args>2050 --tier heavy --controller \"spec-433\"</command-args>'
human() { printf '{"type":"user","origin":{"kind":"human"},"message":{"role":"user","content":"%s"}}\n' "$1"; }
transcript="$tmp/t.jsonl"; human "$brief" > "$transcript"
spec="$tmp/spec.jsonl"; human "${brief//\/implement</\/implement-spec<}" > "$spec"
other="$tmp/other.jsonl"; human 'just a chat' > "$other"
drain="$tmp/drain.jsonl"; human "${brief//spec-433/drain}" > "$drain"
adopted="$tmp/adopted.jsonl"; { cat "$transcript"; printf '{"type":"user","isMeta":true,"origin":{"kind":"peer","name":"skills-new"},"message":{"role":"user","content":"Your controller is now skills-new"}}\n'; } > "$adopted"

fails=0
pass() { echo "PASS: $1"; }
fail() { echo "FAIL: $1"; echo "  rc: $rc out: $out calls: $calls"; fails=1; }
# run <transcript> <to> <stub out> <stub rc> [tool] -> sets $out $rc $calls
run() {
  rm -f "$tmp/resolve.called"
  out=$(jq -nc --arg t "$1" --arg to "$2" --arg tool "${5:-SendMessage}" --arg cwd "$work" \
          '{hook_event_name:"PreToolUse",tool_name:$tool,tool_use_id:"tu",transcript_path:$t,cwd:$cwd,tool_input:{to:$to,message:"PR up"}}' \
        | env HOME="$home" PATH="$stubdir:$PATH" STUB_OUT="$3" STUB_RC="$4" bash "$hook" 2>&1); rc=$?
  calls=$(cat "$tmp/resolve.called" 2>/dev/null)
}
# expect_deny <name> <resolved> <literal>
expect_deny() {
  local want="send to \"$2\" instead; resolve-controller \"$3\" printed it"
  if [ "$rc" = 0 ] \
     && [ "$(jq -r '.hookSpecificOutput.hookEventName + " " + .hookSpecificOutput.permissionDecision' <<<"$out" 2>/dev/null)" = "PreToolUse deny" ] \
     && [[ "$(jq -r '.hookSpecificOutput.permissionDecisionReason' <<<"$out" 2>/dev/null)" == *"$want"* ]] \
     && [ "$(jq -r '.hookSpecificOutput | has("updatedInput")' <<<"$out" 2>/dev/null)" = false ] \
     && [ "$calls" = "$work|$3" ]; then pass "$1"; else fail "$1 — want a deny naming $2"; fi
}
expect_allow() { [ "$rc" = 0 ] && [ -z "$out" ] && pass "$1" || fail "$1 — want allowed with no output"; }
expect_unchecked() { expect_allow "$1"; [ -z "$calls" ] && pass "$1: resolve-controller not called" || fail "$1 — resolve-controller was called"; }

run "$transcript" spec-433 spec-433-d7 0
expect_deny "a send to the brief's literal is denied when it resolves to another name" spec-433-d7 spec-433

grep -q $'refused\t.*send to spec-433.*spec-433-d7' "$log" 2>/dev/null && pass "…and the refusal is logged" || fail "refusal log: $(cat "$log" 2>/dev/null)"

run "$spec" spec-433 spec-433-d7 0
expect_deny "an /implement-spec brief is a worker too" spec-433-d7 spec-433

run "$transcript" "spec-433 [ab12]" spec-433-d7 0
expect_deny "the literal with SendMessage's [ref] suffix is the literal" spec-433-d7 spec-433

run "$adopted" skills-new skills-new-4f 0
expect_deny "after a hand-off the new controller name is the literal" skills-new-4f skills-new

run "$adopted" spec-433 spec-433-d7 0
expect_unchecked "after a hand-off the brief's old name is any other to"

run "$transcript" spec-433 spec-433 0
expect_allow "a literal that resolves to itself is sent unchanged"
[ "$calls" = "$work|spec-433" ] && pass "…after asking resolve-controller" || fail "self-resolve — want one call"

rm -f "$log"
run "$transcript" spec-433 "" 1
expect_allow "a resolve-controller that exits non-zero never blocks the send"
grep -q $'not-checked.*exit 1' "$log" 2>/dev/null && pass "…and the unchecked send is logged" || fail "non-zero — log: $(cat "$log" 2>/dev/null)"

run "$transcript" spec-433 spec-433-d7 1
expect_allow "output beside a non-zero exit is not a resolution"

rm -f "$log"
run "$transcript" spec-433 "" 0
expect_allow "an empty answer is not a resolution"
grep -q 'not-checked' "$log" 2>/dev/null && pass "…and the unchecked send is logged" || fail "empty — log: $(cat "$log" 2>/dev/null)"

run "$transcript" spec-433-d7 other 0
expect_unchecked "a to that is not the literal"

run "$drain" drain other 0
expect_unchecked "a drain controller is no session"

run "$other" spec-433 spec-433-d7 0
expect_unchecked "a non-worker session"

run "$transcript" spec-433 spec-433-d7 0 Bash
expect_unchecked "a tool other than SendMessage"

# A cwd the hook cannot enter: resolve-controller would answer for another
# directory (#1980), so nothing is asked and the send passes, logged.
for bad in "$tmp/gone" ""; do
  rm -f "$log"; keep=$work; work=$bad
  run "$transcript" spec-433 spec-433-d7 0
  work=$keep
  expect_unchecked "an unusable event cwd '$bad'"
  grep -q 'not-checked.*cwd' "$log" 2>/dev/null && pass "…and the unchecked send is logged" || fail "cwd '$bad' — log: $(cat "$log" 2>/dev/null)"
done

# The budget: resolve-controller may take its 10 s herdr query (herdr.rs
# HERDR_QUERY_TIMEOUT) plus its 3 s socket connect, so the hook's limit must
# exceed 13 s, and the registered hook timeout must exceed that limit by the
# transcript read (up to 4 s). A `timeout` stub records the limit.
real_timeout=$(command -v timeout)
cat > "$stubdir/timeout" <<STUB
#!/usr/bin/env bash
case "\$2" in resolve-controller) echo "\$1" > "$tmp/limit" ;; esac
exec "$real_timeout" "\$@"
STUB
chmod +x "$stubdir/timeout"
run "$transcript" spec-433 spec-433-d7 0
limit=$(cat "$tmp/limit" 2>/dev/null); rm -f "$stubdir/timeout"
[ "${limit:-0}" -gt 13 ] && pass "resolve-controller gets longer than its own bounds" || fail "limit: ${limit:-none}"
outer=$(jq '[.hooks.PreToolUse[].hooks[] | select(.command | endswith("/worker-send-refuse.sh")) | .timeout][0]' "$here/../settings.json")
[ "${outer:-0}" -ge $((${limit:-0} + 4)) ] && pass "the registered hook timeout covers that limit and the transcript read" || fail "outer $outer limit ${limit:-none}"

# A hook on this path exits without reading stdin, so the event is fed by
# here-string: a piped writer dies of SIGPIPE and pipefail reports 141 (#2507).
# The padding, past the pipe buffer, makes a reintroduced pipe fail every time.
# A lib that cannot be loaded allows the send and says so.
rm -f "$log"
mkdir -p "$tmp/nolib" && cp "$hook" "$tmp/nolib/"
event=$(jq -nc --arg t "$transcript" '{tool_name:"SendMessage",transcript_path:$t,tool_input:{to:"spec-433",message:("x" * 200000)}}')
out=$(HOME="$home" PATH="$stubdir:$PATH" bash "$tmp/nolib/worker-send-refuse.sh" 2>&1 <<<"$event"); rc=$? calls=""
expect_allow "a hook with no sibling lib allows the send"
grep -q 'lib-missing' "$log" 2>/dev/null && pass "…and logs lib-missing" || fail "lib-missing — log: $(cat "$log" 2>/dev/null)"

# The registration: a PreToolUse entry matching SendMessage calls this hook.
settings="$here/../settings.json"
jq -e '[.hooks.PreToolUse[] | select(.matcher == "SendMessage") | .hooks[].command | select(endswith("/flow/claude/hooks/worker-send-refuse.sh"))] | length == 1' "$settings" >/dev/null \
  && pass "settings.json registers the hook under PreToolUse SendMessage" || { echo "FAIL: not registered under PreToolUse SendMessage in $settings"; fails=1; }

[ "$fails" = 0 ] && echo "ALL PASS" || { echo "FAILURES"; exit 1; }
