#!/usr/bin/env bash
# Contract test for worker-stop-alert.sh: how the controller is
# resolved, how delivery fails, and one alert per turn.
# Runs offline; no real session is touched.
# Run: bash flow/claude/hooks/worker-stop-resolution.test.sh
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/worker-stop-alert-testlib.sh"

brief_no_report() { human "$brief"; assistant_text "done, report in my pane"; }
t="$tmp/no-report.jsonl"; brief_no_report > "$t"

reset_log
t="$tmp/torn.jsonl"
{ human "$brief"; send x1 "skills-b6"; denied x1;
  printf '{"type":"assistant","message":{"role":"assistant","content":[{"type":"tool_use","id":"n1","name":"SendMessage","input":{"to":null}}]}}\n';
  printf '{"type":"assistant","message":{"con'; } > "$t"
run "torn last line" "$t"
expect_alert "a half-written last line and a non-string recipient still alert"

# The brief carries the controller's herdr agent name, which a compliant
# worker resolves to a live session name before sending: the two differ, so
# matching the brief's literal directly would miss a delivered report and,
# when an alert is owed, find no session to deliver to. Resolve
# through `herdr agent list` (agent name -> agent_session id) and the live
# registry (session id -> current name) first.
reset_log
printf '{"pid":%s,"procStart":"%s","sessionId":"sess-hctl99","name":"skills-c7","messagingSocketPath":"%s"}\n' "$$" "$ctl_start" "$wa_sock" > "$home/.claude/sessions/$$.json"
printf '%s\n' '{"result":{"agents":[{"name":"hctl-99","pane_id":"w9:p1","agent_session":{"value":"sess-hctl99"}}]}}' > "$tmp/agent-list.json"
herdr_brief='<command-message>implement</command-message>\n<command-name>/implement</command-name>\n<command-args>820 --tier heavy --controller \"hctl-99\"</command-args>'
t="$tmp/herdr-name-reported.jsonl"
{ human "$herdr_brief"; send s1 "skills-c7"; ok s1; assistant_text "PR up sent"; } > "$t"
run "herdr-name controller, report to the resolved session" "$t"
expect_reported "a report addressed to the resolved session name counts as reported when the brief carries a herdr agent name"
# A report addressed to the brief's own literal herdr name (never resolved)
# also counts: nothing requires a worker to resolve before sending, and
# resolve-controller itself refuses a live session with no name, so a
# session this can't name is one a compliant worker couldn't have addressed
# either.
reset_log
t="$tmp/herdr-name-literal.jsonl"
{ human "$herdr_brief"; send s1 "hctl-99"; ok s1; assistant_text "PR up sent"; } > "$t"
run "herdr-name controller, report to the brief's own literal" "$t"
expect_reported "a report addressed to the brief's literal herdr name also counts as reported"
reset_log
t="$tmp/herdr-name-silent.jsonl"
{ human "$herdr_brief"; assistant_text "done, no report"; } > "$t"
run "herdr-name controller, no report" "$t"
expect_alert "a herdr-name controller with no report still resolves the controller and alerts"
# Restore the registry and agent list the tests below expect.
ctl_record
printf '%s\n' "$agents_ok" > "$tmp/agent-list.json"

# `resolve_session`'s fields are joined on `\x1f`, not a tab, precisely so a
# `.sessionId`-less record doesn't shift `.name`/`.messagingSocketPath` into
# each other's variables — a live session can genuinely lack a sessionId
# (`flow/lane/src/sessions.rs` defaults it to `""`). Witnessed by resolving
# through the socket alone.
reset_log
printf '{"pid":%s,"procStart":"%s","name":"skills-nosid","messagingSocketPath":"/run/nosid.sock"}\n' "$$" "$ctl_start" > "$home/.claude/sessions/$$.json"
nosid_brief='<command-message>implement</command-message>\n<command-name>/implement</command-name>\n<command-args>820 --tier heavy --controller \"skills-nosid\"</command-args>'
t="$tmp/nosid-reported.jsonl"
{ human "$nosid_brief"; send s1 "uds:/run/nosid.sock"; ok s1; assistant_text "PR up sent"; } > "$t"
run "controller record with no sessionId, report to its socket" "$t"
expect_reported "a live record with a name and a socket but no sessionId still resolves the socket, not a field shifted by the missing one"
ctl_record

# A herdr-resolved session whose live record has no `.name`: nothing to match
# a report against, but the socket still resolves from the session id, so a
# genuinely silent stop still alerts instead of ending in "no live session
# record".
reset_log
printf '{"pid":%s,"procStart":"%s","sessionId":"sess-nopanel","messagingSocketPath":"%s"}\n' "$$" "$ctl_start" "$wa_sock" > "$home/.claude/sessions/$$.json"
printf '%s\n' '{"result":{"agents":[{"name":"hctl-nopanel","pane_id":"w9:p1","agent_session":{"value":"sess-nopanel"}}]}}' > "$tmp/agent-list.json"
nopanel_brief='<command-message>implement</command-message>\n<command-name>/implement</command-name>\n<command-args>820 --tier heavy --controller \"hctl-nopanel\"</command-args>'
t="$tmp/nopanel-silent.jsonl"
{ human "$nopanel_brief"; assistant_text "done, no report"; } > "$t"
run "herdr-resolved session id, live record has no name" "$t"
expect_alert "the socket is found via the herdr-resolved session id alone, even though the record has nothing to match a report against"
ctl_record
printf '%s\n' "$agents_ok" > "$tmp/agent-list.json"

# The same nameless session, but WITH a socket: a nameless live session
# still sends and receives cross-session messages (every one carries
# `from="uds:<its socket>"`, and a reply copies that address), so a report
# it delivers to that socket is real even though nothing can match it by
# name. `resolve_session` must not require a non-empty `.name` to return the
# socket, or this report reads as silent.
reset_log
printf '{"pid":%s,"procStart":"%s","sessionId":"sess-nosockname","messagingSocketPath":"/run/nosockname.sock"}\n' "$$" "$ctl_start" > "$home/.claude/sessions/$$.json"
printf '%s\n' '{"result":{"agents":[{"name":"hctl-nosockname","pane_id":"w9:p1","agent_session":{"value":"sess-nosockname"}}]}}' > "$tmp/agent-list.json"
nosockname_brief='<command-message>implement</command-message>\n<command-name>/implement</command-name>\n<command-args>820 --tier heavy --controller \"hctl-nosockname\"</command-args>'
t="$tmp/nosockname-reported.jsonl"
{ human "$nosockname_brief"; send s1 "uds:/run/nosockname.sock"; ok s1; assistant_text "PR up sent"; } > "$t"
run "nameless herdr-resolved session, report to its socket" "$t"
expect_reported "a report addressed to a nameless controller's socket counts as reported"
ctl_record
printf '%s\n' "$agents_ok" > "$tmp/agent-list.json"

# Two live records share the controller's sessionId (the race flow/lane's
# sessions reader documents): the lexically first is nameless, the later one
# named, and the worker reported to the named one's session name. `sid` mode
# must scan every live match, not stop at the nameless one.
reset_log
sleep 60 & race_pid=$!
race_start=$(proc_start "$race_pid")
printf '{"pid":%s,"procStart":"%s","sessionId":"sess-race","messagingSocketPath":"/run/race-nameless.sock"}\n' "$$" "$ctl_start" > "$home/.claude/sessions/$$.json"
printf '{"pid":%s,"procStart":"%s","sessionId":"sess-race","name":"skills-race","messagingSocketPath":"/run/race-named.sock"}\n' "$race_pid" "$race_start" > "$home/.claude/sessions/zz-race.json"
printf '%s\n' '{"result":{"agents":[{"name":"hctl-race","pane_id":"w9:p1","agent_session":{"value":"sess-race"}}]}}' > "$tmp/agent-list.json"
race_brief='<command-message>implement</command-message>\n<command-name>/implement</command-name>\n<command-args>820 --tier heavy --controller \"hctl-race\"</command-args>'
t="$tmp/race-reported.jsonl"
{ human "$race_brief"; send s1 "skills-race"; ok s1; assistant_text "PR up sent"; } > "$t"
run "two live records share the controller sessionId, first nameless" "$t"
expect_reported "a report to the later named record's session name counts even though a nameless record sorts first"
# The mirror: matching the named record must not drop its nameless twin's
# socket, so a report the worker delivered to `uds:<nameless socket>` — the
# address a reply from that record copies — counts too.
reset_log
t="$tmp/race-nameless-socket.jsonl"
{ human "$race_brief"; send s1 "uds:/run/race-nameless.sock"; ok s1; assistant_text "PR up sent"; } > "$t"
run "two live records share the controller sessionId, report to the nameless socket" "$t"
expect_reported "a report to the nameless twin's socket counts as well as the named record's session name"
# The same twins reached without herdr: the brief carries the named record's
# session name, `name` mode resolves it to the shared sessionId, and the
# nameless twin's socket still counts.
reset_log
printf '%s\n' '{"result":{"agents":[]}}' > "$tmp/agent-list.json"
race_name_brief='<command-message>implement</command-message>\n<command-name>/implement</command-name>\n<command-args>820 --tier heavy --controller \"skills-race\"</command-args>'
t="$tmp/race-name-nameless-socket.jsonl"
{ human "$race_name_brief"; send s1 "uds:/run/race-nameless.sock"; ok s1; assistant_text "PR up sent"; } > "$t"
run "session-name brief, twin records, report to the nameless socket" "$t"
expect_reported "a name-resolved controller's nameless twin socket counts as reported"
kill "$race_pid" 2>/dev/null; rm -f "$home/.claude/sessions/zz-race.json"
ctl_record
printf '%s\n' "$agents_ok" > "$tmp/agent-list.json"

reset_log
t="$tmp/not-worker.jsonl"
{ human '<command-name>/implement</command-name>\n<command-args>820</command-args>'; assistant_text "dispatched"; } > "$t"
run "dispatcher" "$t"
expect_none "a session whose brief has no --controller is not a worker"

reset_log
t="$tmp/spec.jsonl"
{ human '<command-name>/implement-spec</command-name>\n<command-args>776 --slots 2 --controller \"skills-b6\"</command-args>'; assistant_text "stopped"; } > "$t"
run "spec run" "$t"
expect_alert "an /implement-spec brief with --controller is a worker" 776

# A dead session file with the controller's name is ignored: its pid is gone.
reset_log
printf '{"pid":999999999,"sessionId":"dead-session","name":"skills-b6"}\n' > "$home/.claude/sessions/0.json"
t="$tmp/no-report.jsonl"
run "dead registry entry" "$t"
expect_alert "a dead registry entry with the controller's name is skipped"
rm -f "$home/.claude/sessions/0.json"

# A stale record whose pid was reused by a live process is skipped: its
# procStart does not match that pid's starttime.
reset_log
printf '{"pid":%s,"procStart":"1","sessionId":"dead-session","name":"skills-b6"}\n' "$$" > "$home/.claude/sessions/0.json"
run "reused pid" "$t"
expect_alert "a same-name record with a reused pid does not hide the real controller"
rm -f "$home/.claude/sessions/0.json"

# Failure paths log `not-sent` with the cause, send nothing, and exit 0 (#1946).
# fail_case <name> <cause substring> : the run just made delivered nothing and
# the log names the cause.
fail_case() {
  if [ -z "$got" ] && grep -qP $'\tnot-sent\t' "$log" 2>/dev/null && grep -qF -- "$2" "$log"; then
    echo "PASS: $1 is logged not-sent naming '$2', nothing sent, exit 0"
  else
    echo "FAIL: $1 — got: $got log: $(cat "$log" 2>/dev/null)"; fails=1
  fi
}
reset_log
mv "$home/.claude/sessions/$$.json" "$tmp/record.bak"
run "no session record" "$t"
fail_case "no session record" "no live session record"
mv "$tmp/record.bak" "$home/.claude/sessions/$$.json"

reset_log
mv "$home/.claude/sessions/$$".*.key "$tmp/key.bak"
run "no key file" "$t"
fail_case "no key file" "no key file"
wa_key "$home/.claude/sessions" "$$"; rm -f "$tmp/key.bak"

reset_log
wa_record "$home/.claude/sessions" "$$" "$ctl_start" "$tmp/absent.sock"
run "socket path missing" "$t"
fail_case "a socket path that does not exist" "does not exist"
wa_dead_socket "$tmp/dead.sock"
reset_log
wa_record "$home/.claude/sessions" "$$" "$ctl_start" "$tmp/dead.sock"
run "socket nobody listens on" "$t"
fail_case "a socket nobody listens on" "$tmp/dead.sock"
ctl_record

# Padded and fed by here-string: see worker-send-alert.test.sh (#2507).
past_pipe_buf=200000
# run_copy <dir> -> sets $out $rc: one Stop event to the hook copied into <dir>
run_copy() {
  local event
  event=$(jq -n --arg t "$t" --argjson pad "$past_pipe_buf" '{hook_event_name:"Stop",session_id:"w",transcript_path:$t,stop_hook_active:false,pad:("x" * $pad)}')
  out=$(HOME="$home" HERDR_PANE_ID="w2W:p1" PATH="$stubdir:$PATH" bash "$1/$(basename "$hook")" 2>&1 <<<"$event"); rc=$?
}
# A deployment missing the sibling lib (install.sh once linked the hook but
# not worker-alert-lib.sh) must fail loud, not join the "not a worker
# transcript" exit 0 via a bare command-not-found on stderr — that would be
# defect class 1 one layer up from the bug this hook exists to catch.
reset_log
nolib="$tmp/nolib"; mkdir -p "$nolib"; cp "$hook" "$nolib/"
run_copy "$nolib"
if [ "$rc" = 0 ] && grep -q $'lib-missing\tnot-sent' "$log" 2>/dev/null; then
  echo "PASS: a hook deployed without its sibling lib logs lib-missing and exits 0"
else
  echo "FAIL: a hook deployed without its sibling lib — rc $rc, log: $(cat "$log" 2>/dev/null), out: $out"; fails=1
fi

# A lib that sources cleanly but is missing a function the hook calls (mid-edit
# skew between the symlinked hook and its sibling) must be caught too — not
# just an absent file.
reset_log
partial="$tmp/partial"; mkdir -p "$partial"; cp "$hook" "$partial/"
sed '/^worker_alert_logline() {/,/^}/d' "$here/worker-alert-lib.sh" > "$partial/worker-alert-lib.sh"
run_copy "$partial"
if [ "$rc" = 0 ] && grep -q $'lib-missing\tnot-sent.*worker_alert_logline' "$log" 2>/dev/null; then
  echo "PASS: a hook deployed with an incomplete sibling lib names the missing symbol and exits 0"
else
  echo "FAIL: incomplete lib — rc $rc, log: $(cat "$log" 2>/dev/null), out: $out"; fails=1
fi

# The shared delivery step: a lib without worker_alert_deliver is named as
# the missing symbol, so the hook's symbol list covers it.
reset_log
partial="$tmp/partial-deliver"; mkdir -p "$partial"; cp "$hook" "$partial/"
sed '/^worker_alert_deliver() {/,/^}/d' "$here/worker-alert-lib.sh" > "$partial/worker-alert-lib.sh"
run_copy "$partial"
if [ "$rc" = 0 ] && grep -q $'lib-missing\tnot-sent.*worker_alert_deliver' "$log" 2>/dev/null; then
  echo "PASS: a lib without worker_alert_deliver is named as the missing symbol"
else
  echo "FAIL: lib without worker_alert_deliver — rc $rc, log: $(cat "$log" 2>/dev/null), out: $out"; fails=1
fi

# Each of the hook's own parts is checked the same way (#2533): one absent, and
# one that loads without what the hook takes from it.
parts_dir() { # <dir> -> a deployment of the hook and every lib
  mkdir -p "$1"; cp "$hook" "$here/worker-alert-lib.sh" "$here"/worker-stop-{transcript,outstanding,drain}-lib.sh "$1/"
}
lib_missing_case() { # <name> <dir> <text the log line must hold>
  run_copy "$2"
  if [ "$rc" = 0 ] && grep -q $'lib-missing\tnot-sent.*'"$3" "$log" 2>/dev/null; then
    echo "PASS: $1 is logged lib-missing and exits 0"
  else
    echo "FAIL: $1 — rc $rc, log: $(cat "$log" 2>/dev/null), out: $out"; fails=1
  fi
}
for part in transcript outstanding drain; do
  reset_log; parts_dir "$tmp/no-$part"; rm "$tmp/no-$part/worker-stop-$part-lib.sh"
  lib_missing_case "a hook deployed without worker-stop-$part-lib.sh" "$tmp/no-$part" "worker-stop-$part-lib.sh"
done
for case in transcript:worker_stop_entries outstanding:worker_stop_writers outstanding:worker_stop_live_workers drain:hold_without_pr; do
  part=${case%:*} fn=${case#*:}
  reset_log; parts_dir "$tmp/less-$fn"
  echo "unset -f $fn" >> "$tmp/less-$fn/worker-stop-$part-lib.sh"
  lib_missing_case "a part lib without $fn" "$tmp/less-$fn" "worker-stop-$part-lib.sh loaded but does not define $fn"
done
for case in transcript:worker_stop_jq_turn outstanding:worker_stop_jq_outstanding; do
  part=${case%:*} var=${case#*:}
  reset_log; parts_dir "$tmp/less-$var"
  echo "unset $var" >> "$tmp/less-$var/worker-stop-$part-lib.sh"
  lib_missing_case "a part lib without $var" "$tmp/less-$var" "worker-stop-$part-lib.sh loaded but does not set $var"
done

# An older install left a symlink in ~/.claude/hooks/ pointing at this
# directory. The lib is found beside the symlink's target, not beside the
# symlink: before that, until someone re-ran install.sh, every stop on the
# box logged lib-missing and a genuinely silent stop went unalerted.
reset_log
printf '{"result":{"agents":[{"pane_id":"w9:p1","agent_session":{"value":"ctl-session"}}]}}\n' > "$tmp/agent-list.json"
linked="$tmp/linked"; mkdir -p "$linked"; ln -s "$hook" "$linked/$(basename "$hook")"
rm -f "$inbox"/frames/[0-9]*; before=$(sent_lines)
out=$(jq -n --arg t "$t" '{hook_event_name:"Stop",session_id:"w",transcript_path:$t,stop_hook_active:false}' \
      | HOME="$home" HERDR_PANE_ID="w2W:p1" PATH="$stubdir:$PATH" bash "$linked/$(basename "$hook")" 2>&1)
collect "$before"
expect_alert "a hook symlinked alone into another directory finds its lib beside the target and alerts"

# #1945: several genuinely silent stops in one turn send one alert.
reset_log
t="$tmp/many-stops.jsonl"
{ human "$brief"; work; assistant_text "stop one"; } > "$t"
run "turn stop 1" "$t"; expect_alert "first silent stop of a turn alerts"
for k in 2 3; do
  assistant_text "stop $k" >> "$t"
  run "turn stop $k" "$t"; expect_none "silent stop $k of the same turn does not alert again"
done
if [ "$(grep -c $'\tsent\t' "$log")" = 1 ]; then echo "PASS: the log holds one sent alert for the turn"
else echo "FAIL: want one sent line for the turn: $(cat "$log")"; fails=1; fi

# A delivery that failed does not use up the turn's alert.
reset_log
t="$tmp/failed-delivery.jsonl"
{ human "$brief"; work; assistant_text "stop one"; } > "$t"
mv "$home/.claude/sessions/$$".*.key "$tmp/key.bak"
run "unsent stop 1" "$t"
wa_key "$home/.claude/sessions" "$$"; rm -f "$tmp/key.bak"
assistant_text "stop two" >> "$t"
run "unsent stop 2" "$t"
expect_alert "a stop after a not-sent alert in the same turn is tried again"

[ "$fails" = 0 ] && echo "ALL PASS" || { echo "FAILURES"; exit 1; }
