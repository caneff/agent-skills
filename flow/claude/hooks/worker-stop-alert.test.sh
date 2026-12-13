#!/usr/bin/env bash
# Contract test for worker-stop-alert.sh: a synthetic Stop event and
# transcript -> one peer-message frame on the controller's fake inbox (#1946),
# or none, and never a `herdr agent prompt`. Here: the report and the turn.
# Runs offline; no real session is touched.
# Run: bash flow/claude/hooks/worker-stop-alert.test.sh
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/worker-stop-alert-testlib.sh"


# A worker whose turn ended with no report alerts the controller.
reset_log
t="$tmp/no-report.jsonl"
{ human "$brief"; assistant_text "done, report in my pane"; } > "$t"
run "no report" "$t"
expect_alert "worker that never reported alerts the controller"
# Read the recorded file itself: `$(...)` would strip a trailing newline.
# Read from the frame itself: `$(...)` would strip a trailing newline.
if [ "$(wc -l < "$(wa_newest "$inbox")")" = 2 ] \
   && sed -n 2p "$(wa_newest "$inbox")" | jq -e '.message.content | (contains("\n") or startswith("! ")) | not' >/dev/null; then
  echo "PASS: alert is one line with no \`! \` command"
else
  echo "FAIL: alert text is not one plain line: $text"; fails=1
fi

# The same stop, evaluated again, does not re-fire; a later stop does.
run "same stop again" "$t"
expect_none "a re-evaluated stop that already alerted does not re-fire"
assistant_text "woke on a notification, still no report" >> "$t"
run "a later stop" "$t"
expect_none "a later stop in the same turn does not alert again (#1945)"
human "next prompt" >> "$t"; assistant_text "again no report" >> "$t"
run "a later turn" "$t"
expect_alert "a stop in a later turn, still without a report, alerts"

# stop_hook_active: the harness is re-running Stop hooks for this stop.
reset_log
run "stop_hook_active" "$t" true
expect_none "stop_hook_active does not alert"

reset_log
t="$tmp/reported.jsonl"
{ human "$brief"; send s1 "skills-b6"; ok s1; assistant_text "PR up sent"; } > "$t"
run "reported" "$t"
expect_none "a successful SendMessage to the controller counts as reported"

reset_log
t="$tmp/question.jsonl"
{ human "$brief"; send q1 "skills-b6"; ok q1; assistant_text "waiting on the ruling"; } > "$t"
run "question" "$t"
expect_none "a question sent by SendMessage, then a stop to wait, counts as reported"

reset_log
t="$tmp/denied.jsonl"
{ human "$brief"; send d1 "skills-b6"; denied d1; assistant_text "report denied"; } > "$t"
run "denied" "$t"
expect_alert "a denied SendMessage counts as not reported (#466)"

reset_log
t="$tmp/unsuccessful.jsonl"
{ human "$brief"; send f1 "skills-b6";
  printf '{"type":"user","message":{"role":"user","content":[{"type":"tool_result","tool_use_id":"f1","content":"not sent"}]},"toolUseResult":{"success":false,"message":"not sent"}}\n'; } > "$t"
run "success false" "$t"
expect_alert "a SendMessage result with success:false counts as not reported"

reset_log
t="$tmp/other-recipient.jsonl"
{ human "$brief"; send o1 "someone-else"; ok o1; } > "$t"
run "other recipient" "$t"
expect_alert "a SendMessage to someone other than the controller is not a report"

reset_log
t="$tmp/ref.jsonl"
{ human "$brief"; send r1 "skills-b6 [3fa9c1]"; ok r1; } > "$t"
run "name with ref" "$t"
expect_none "a SendMessage to 'controller [ref]' counts as reported"

reset_log
printf '{"pid":%s,"procStart":"%s","sessionId":"ctl-session","name":"skills-b6","messagingSocketPath":"%s"}\n' "$$" "$ctl_start" "$wa_sock" > "$home/.claude/sessions/$$.json"
t="$tmp/uds.jsonl"
{ human "$brief"; peer "ruling"; send u1 "uds:$wa_sock"; ok u1; } > "$t"
run "uds reply" "$t"
expect_none "a reply to the controller's uds: address counts as reported"

# A peer message from a session that is not the controller (a worker this
# worker dispatched, #1945) does not start a turn that owes the controller a
# report. Runs after the uds record above, so the controller has a socket.
reset_log
t="$tmp/third-party-after-report.jsonl"
{ human "$brief"; send s1 "skills-b6"; ok s1;
  peer_from "uds:/run/other.sock" "implement-231-88" "idle"; work; assistant_text "noted"; } > "$t"
run "third-party peer after report" "$t"
expect_reported "a peer message from a third session starts no turn, so the earlier report stands"

reset_log
t="$tmp/subworker-alert-after-report.jsonl"
{ human "$brief"; send s1 "skills-b6"; ok s1;
  human "[worker-stop-alert] worker #231 stopped without reporting to skills-b6"; work; assistant_text "noted"; } > "$t"
run "sub-worker stop alert after report" "$t"
expect_reported "a sub-worker's stop alert (a human prompt) starts no turn owed to the controller"

reset_log
# Guard only: this one also passes on the pre-#1945 hook; the test above is
# the one that fails without the fix.
t="$tmp/third-party-never-reported.jsonl"
{ human "$brief"; work; peer_from "uds:/run/other.sock" "implement-231-88" "idle"; assistant_text "noted"; } > "$t"
run "third-party peer, never reported" "$t"
expect_alert "a third-party peer message does not hide a worker that never reported"

reset_log
t="$tmp/controller-by-socket.jsonl"
{ human "$brief"; send s1 "skills-b6"; ok s1;
  peer_from "uds:$wa_sock" "renamed-ctl" "fix this"; work; assistant_text "fixed"; } > "$t"
run "controller peer matched by socket" "$t"
expect_alert "a peer message from the controller's socket starts a turn even under another name"

reset_log
t="$tmp/stale-report.jsonl"
# The worker did the fix work the message asked for and then stopped: work
# since the last report is what makes the report stale.
{ human "$brief"; send s1 "skills-b6"; ok s1; peer "Gemini findings, fix and send PR up again"; work; assistant_text "fixed"; } > "$t"
run "report before the controller's next message" "$t"
expect_alert "a report from an earlier turn does not cover a later peer-started turn"

reset_log
t="$tmp/notification.jsonl"
{ human "$brief"; send s1 "skills-b6"; ok s1; notification "background task done"; assistant_text "noted"; } > "$t"
run "task notification after report" "$t"
expect_none "a task notification does not start a turn that needs a report"

# Already reported, then answered a message that needed no reply (the false
# alert a diligent controller manufactures for itself by closing its own
# loops). Nothing was done since the report, so the report still stands.
reset_log
t="$tmp/loop-closed.jsonl"
{ human "$brief"; send s1 "skills-b6"; ok s1; peer "merged, sha 1a2b3c — nothing needed"; assistant_text "noted"; } > "$t"
run "message needing no reply" "$t"
expect_none "a message needing no reply, answered with no work, does not alert"

# A report sent inside this turn stands even though the worker kept working
# after it — the other half of the reported verdict, which the loop-closed
# rule above does not cover because work followed the report.
reset_log
t="$tmp/reported-then-worked.jsonl"
{ human "$brief"; peer "what does the failing check say?"; work; send s1 "skills-b6"; ok s1;
  work; assistant_text "answered, then kept going"; } > "$t"
run "reported this turn, then kept working" "$t"
expect_none "a report inside this turn covers the stop even when work followed it"

[ "$fails" = 0 ] && echo "ALL PASS" || { echo "FAILURES"; exit 1; }
