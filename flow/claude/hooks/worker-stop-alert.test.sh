#!/usr/bin/env bash
# Contract test for worker-stop-alert.sh: a synthetic Stop event on stdin, a
# synthetic transcript, a scratch HOME holding the sessions registry, and a
# stubbed `herdr` on PATH and a fake controller inbox socket -> exactly one
# peer-message frame on that socket (#1946), or none, and never a `herdr agent
# prompt`. Runs offline; no real session is touched.
# Run: bash flow/claude/hooks/worker-stop-alert.test.sh
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
hook="$here/worker-stop-alert.sh"

tmp=$(mktemp -d)
. "$here/worker-alert-testlib.sh"
trap 'kill_inboxes; rm -rf "$tmp"' EXIT

# herdr stub: `agent list` names the controller's agent by its session id,
# `agent get` names the worker's agent, `agent prompt` records that it was
# called (the hook must never call it).
stubdir="$tmp/bin"
mkdir -p "$stubdir"
cat > "$stubdir/herdr" <<STUB
#!/usr/bin/env bash
case "\$1 \$2" in
  "agent list") cat "$tmp/agent-list.json" ;;
  "agent get") printf '{"result":{"agent":{"name":"skills-820","pane_id":"%s"}}}\n' "\$3" ;;
  "agent prompt") echo "\$*" >> "$tmp/prompt.called" ;;
esac
STUB
chmod +x "$stubdir/herdr"

home="$tmp/home"
mkdir -p "$home/.claude/sessions"
# The controller session is this test's own shell: a live pid whose
# procStart is its /proc starttime (field 22).
proc_start() { # <pid> -> its /proc starttime, field 22 (the 20th after `(comm) `)
  local stat; stat=$(cat "/proc/$1/stat") && (set -- ${stat##*) }; echo "${20}")
}
ctl_start=$(proc_start $$)
wa_start_inbox "$tmp/inbox" ctl
inbox="$tmp/inbox"
wa_key "$home/.claude/sessions" "$$"
ctl_record() { wa_record "$home/.claude/sessions" "$$" "$ctl_start" "$wa_sock"; }
ctl_record
agents_ok='{"result":{"agents":[{"pane_id":"w9:p1","agent_session":{"value":"ctl-session"}},{"pane_id":"w0:p1","agent_session":{"value":"dead-session"}}]}}'
printf '%s\n' "$agents_ok" > "$tmp/agent-list.json"
log="$home/.claude/worker-stop-alerts.log"

brief='<command-message>implement</command-message>\n<command-name>/implement</command-name>\n<command-args>820 --tier heavy --controller \"skills-b6\"</command-args>'

human() { printf '{"type":"user","origin":{"kind":"human"},"message":{"role":"user","content":"%s"}}\n' "$1"; }
assistant_text() { printf '{"type":"assistant","message":{"role":"assistant","content":[{"type":"text","text":"%s"}]}}\n' "$1"; }
# send <id> <to> ; ok <id> ; denied <id>
send() { printf '{"type":"assistant","message":{"role":"assistant","content":[{"type":"tool_use","id":"%s","name":"SendMessage","input":{"to":"%s","message":"x"}}]}}\n' "$1" "$2"; }
ok() { printf '{"type":"user","message":{"role":"user","content":[{"type":"tool_result","tool_use_id":"%s","content":"sent"}]},"toolUseResult":{"success":true,"message":"sent"}}\n' "$1"; }
denied() { printf '{"type":"user","message":{"role":"user","content":[{"type":"tool_result","tool_use_id":"%s","content":"Permission for this action has been denied.","is_error":true}]},"toolUseResult":"Error: Permission for this action has been denied."}\n' "$1"; }
peer() { printf '{"type":"user","isMeta":true,"origin":{"kind":"peer","name":"skills-b6"},"message":{"role":"user","content":"%s"}}\n' "$1"; }
# peer_from <from> <name> <text> : a peer message from a named sender and socket.
peer_from() { printf '{"type":"user","isMeta":true,"origin":{"kind":"peer","from":"%s","name":"%s"},"message":{"role":"user","content":"%s"}}\n' "$1" "$2" "$3"; }
notification() { printf '{"type":"user","origin":{"kind":"task-notification"},"message":{"role":"user","content":"%s"}}\n' "$1"; }
# launch <agentId> ; teammate_launch <agentId> [name] ; handback <agentId>
launch() { printf '{"type":"user","message":{"role":"user","content":[{"type":"tool_result","tool_use_id":"t-%s","content":"Async agent launched"}]},"toolUseResult":{"isAsync":true,"status":"async_launched","agentId":"%s"}}\n' "$1" "$1"; }
# The Agent-tool-as-teammate shape: status teammate_spawned, id under
# agent_id (snake_case), no agentId field at all. <name> defaults to <agentId>
# for a bare (unqualified) id; pass it explicitly for a qualified one
# (`name@session-...`) since the bare name is what a real report's
# teammate_id carries.
teammate_launch() { local id=$1 name=${2:-$1}; printf '{"type":"user","message":{"role":"user","content":[{"type":"tool_result","tool_use_id":"t-%s","content":"Spawned successfully."}]},"toolUseResult":{"status":"teammate_spawned","agent_id":"%s","name":"%s"}}\n' "$id" "$id" "$name"; }
handback() { printf '{"type":"user","origin":{"kind":"peer","from":"%s","senderTaskId":"%s","handback":true},"message":{"role":"user","content":"[Subagent hand-back] report"}}\n' "$1" "$1"; }
# teammate_report <bare-id> : a named teammate's actual return shape — a
# plain-text message with no `origin` field at all, carrying a
# `<teammate-message teammate_id="...">` wrapper around an idle_notification.
teammate_report() { printf '{"type":"user","message":{"role":"user","content":"Another Claude session sent a message:\\n<teammate-message teammate_id=\\"%s\\" color=\\"blue\\">\\n{\\"type\\":\\"idle_notification\\",\\"from\\":\\"%s\\",\\"idleReason\\":\\"available\\",\\"result\\":\\"ok\\"}\\n</teammate-message>"}}\n' "$1" "$1"; }
# bg_launch <task-id> : a Bash with run_in_background:true — an assistant
# tool_use plus the result whose toolUseResult carries `backgroundTaskId` It
# is resolved by a `<task-id>` notification carrying a `<status>`.
bg_launch() { printf '{"type":"assistant","message":{"role":"assistant","content":[{"type":"tool_use","id":"tu-%s","name":"Bash","input":{"command":"just check-full","run_in_background":true}}]}}\n' "$1"
  printf '{"type":"user","message":{"role":"user","content":[{"type":"tool_result","tool_use_id":"tu-%s","content":"Command running in background with ID: %s"}]},"toolUseResult":{"stdout":"","stderr":"","interrupted":false,"isImage":false,"noOutputExpected":false,"backgroundTaskId":"%s"}}\n' "$1" "$1" "$1"; }
# monitor_launch <task-id> : the Monitor tool's launch result.
monitor_launch() { printf '{"type":"assistant","message":{"role":"assistant","content":[{"type":"tool_use","id":"tu-%s","name":"Monitor","input":{"command":"tail -F progress","description":"job progress"}}]}}\n' "$1"
  printf '{"type":"user","message":{"role":"user","content":[{"type":"tool_result","tool_use_id":"tu-%s","content":"Monitor started (task %s)"}]},"toolUseResult":{"taskId":"%s","timeoutMs":1800000,"persistent":false}}\n' "$1" "$1" "$1"; }
# task_done <task-id> [status] : the terminal notification for a background
# shell or a monitor — a `<task-id>` with a `<status>`.
task_done() { printf '{"type":"user","origin":{"kind":"task-notification"},"message":{"role":"user","content":"<task-notification>\\n<task-id>%s</task-id>\\n<status>%s</status>\\n<summary>done</summary>\\n</task-notification>"}}\n' "$1" "${2:-completed}"; }
# monitor_event <task-id> : a Monitor event notification — a `<task-id>` with
# no `<status>`. The monitor is still running, so this is not a return.
monitor_event() { printf '{"type":"user","origin":{"kind":"task-notification"},"message":{"role":"user","content":"<task-notification>\\n<task-id>%s</task-id>\\n<summary>Monitor event: job progress</summary>\\n<event>13:45:43 tick</event>\\n</task-notification>"}}\n' "$1"; }
# monitor_timeout <task-id> : the Monitor timeout notification — a
# `<task-id>` with no `<status>`, same shape as monitor_event, but the
# monitor has stopped watching, not ticked.
monitor_timeout() { printf '{"type":"user","origin":{"kind":"task-notification"},"message":{"role":"user","content":"<task-notification>\\n<task-id>%s</task-id>\\n<summary>Monitor event: \\"placeholder wait\\"</summary>\\n<event>[Monitor timed out \\u2014 re-arm if needed.]</event>\\n</task-notification>"}}\n' "$1"; }
# monitor_event_mentioning_timeout <task-id> : a real, live Monitor tick
# whose own tailed text merely mentions the timeout phrase — must not be
# misread as the monitor's own timeout (the match has to be the exact marker
# inside `<event>`, not a bare substring test).
monitor_event_mentioning_timeout() { printf '{"type":"user","origin":{"kind":"task-notification"},"message":{"role":"user","content":"<task-notification>\\n<task-id>%s</task-id>\\n<summary>Monitor event: job progress</summary>\\n<event>13:45:43 note: the other Monitor timed out, re-armed it</event>\\n</task-notification>"}}\n' "$1"; }
# task_stop <task-id> : the worker stopping a monitor itself.
task_stop() { printf '{"type":"assistant","message":{"role":"assistant","content":[{"type":"tool_use","id":"ts-%s","name":"TaskStop","input":{"task_id":"%s"}}]}}\n' "$1" "$1"; }
# work : a tool call that is not a report — the mark of a turn that did
# something and therefore owes the controller a report.
work() { printf '{"type":"assistant","message":{"role":"assistant","content":[{"type":"tool_use","id":"e-1","name":"Edit","input":{"file_path":"a.js"}}]}}\n'
  printf '{"type":"user","message":{"role":"user","content":[{"type":"tool_result","tool_use_id":"e-1","content":"ok"}]},"toolUseResult":{"filePath":"a.js"}}\n'; }

# task_poll <id> : a TaskOutput poll of a background task or subagent.
task_poll() { printf '{"type":"assistant","message":{"role":"assistant","content":[{"type":"tool_use","id":"po-%s","name":"TaskOutput","input":{"task_id":"%s"}}]}}\n' "$1" "$1"
  printf '{"type":"user","message":{"role":"user","content":[{"type":"tool_result","tool_use_id":"po-%s","content":"still running"}]},"toolUseResult":{"retrieval_status":"not_ready"}}\n' "$1"; }
# task_poll_denied / task_poll_errored <id> : the same poll, answered by a
# permission denial or a tool error — a call that got no answer about the task.
task_poll_denied() { printf '{"type":"assistant","message":{"role":"assistant","content":[{"type":"tool_use","id":"po-%s","name":"TaskOutput","input":{"task_id":"%s"}}]}}\n' "$1" "$1"
  printf '{"type":"user","message":{"role":"user","content":[{"type":"tool_result","tool_use_id":"po-%s","content":"Permission for this action has been denied.","is_error":true}]},"toolUseResult":"Error: Permission for this action has been denied."}\n' "$1"; }
task_poll_errored() { printf '{"type":"assistant","message":{"role":"assistant","content":[{"type":"tool_use","id":"po-%s","name":"TaskOutput","input":{"task_id":"%s"}}]}}\n' "$1" "$1"
  printf '{"type":"user","message":{"role":"user","content":[{"type":"tool_result","tool_use_id":"po-%s","content":"No task found with ID: %s","is_error":true}]},"toolUseResult":"Error: No task found"}\n' "$1" "$1"; }
# send_text <id> <to> <text> : a SendMessage whose message text matters.
send_text() { printf '{"type":"assistant","message":{"role":"assistant","content":[{"type":"tool_use","id":"%s","name":"SendMessage","input":{"to":"%s","message":"%s"}}]}}\n' "$1" "$2" "$3"; }
# interim <agentId> : a subagent's interim task-notification — `completed`
# status, but the agent is itself waiting on background work and has not
# handed back (#1960). Same task-id notifies again at its real hand-back.
interim() { printf '{"type":"user","origin":{"kind":"task-notification"},"message":{"role":"user","content":"<task-notification>\\n<task-id>%s</task-id>\\n<status>completed</status>\\n<summary>Agent \\"Correctness review\\" is waiting on its own background work</summary>\\n<result>This agent has not reported yet: it is waiting on its own background work.</result>\\n</task-notification>"}}\n' "$1"; }
# bash_cmd <text> : a Bash call whose command merely mentions text.
bash_cmd() { printf '{"type":"assistant","message":{"role":"assistant","content":[{"type":"tool_use","id":"bc-1","name":"Bash","input":{"command":"%s"}}]}}\n' "$1"; }

# dispatch <agent> : an `implement-dispatch` call and its report, the shape a
# spec run's transcript carries for each worker it starts (#1945).
dispatch() { printf '{"type":"assistant","message":{"role":"assistant","content":[{"type":"tool_use","id":"dp-%s","name":"Bash","input":{"command":"implement-dispatch 1 --run r"}}]}}\n' "$1"
  printf '{"type":"user","message":{"role":"user","content":[{"type":"tool_result","tool_use_id":"dp-%s","content":"dispatched #1 (sonnet, heavy tier, run r, controller skills-b6)\\nworktree: /w/implement-1\\nbranch:   implement-1\\nagent:    %s\\nsession:  implement-1-3c\\ncleanup:  merge-cleanup implement-1"}]},"toolUseResult":{"stdout":"x","stderr":""}}\n' "$1" "$1" "$1"; }
# dispatch_error <agent> : the same report saved as a failed command's string
# result, each line prefixed `[<n>] ` the way a controller's loop prints it
# (both shapes in the #1945 evidence transcript, session 967545ab).
dispatch_error() { printf '{"type":"assistant","message":{"role":"assistant","content":[{"type":"tool_use","id":"de-%s","name":"Bash","input":{"command":"for n in 1; do implement-dispatch $n | sed s/^/[$n]/; done"}}]}}\n' "$1"
  printf '{"type":"user","message":{"role":"user","content":[{"type":"tool_result","tool_use_id":"de-%s","content":"Exit code 5\\n[1] dispatched #1 (sonnet, run r)\\n[1] worktree: /w/implement-1\\n[1] agent:    %s\\n[1] session:  s"}]},"toolUseResult":"Error: Exit code 5\\n[1] dispatched #1 (sonnet, run r)\\n[1] agent:    %s"}\n' "$1" "$1" "$1"; }
# not_dispatch <name> : unrelated command output with an `agent:` line.
not_dispatch() { printf '{"type":"user","message":{"role":"user","content":[{"type":"tool_result","tool_use_id":"nd-1","content":"a doc says dispatched #1 is printed first\\nagent:    %s\\n"}]},"toolUseResult":{"stdout":"x","stderr":""}}\n' "$1"; }
# agents_live <name>... : the herdr list with the controller's pane and these
# named worker agents.
agents_live() { local a='{"pane_id":"w9:p1","agent_session":{"value":"ctl-session"}}' nm
  for nm in "$@"; do a="$a,{\"name\":\"$nm\",\"pane_id\":\"w5:p1\",\"agent_session\":{\"value\":\"x-$nm\"}}"; done
  printf '{"result":{"agents":[%s]}}\n' "$a" > "$tmp/agent-list.json"; }

fails=0
# sent_lines -> how many `sent` lines the log holds now.
sent_lines() { wa_sent_lines "$log"; }
# collect <sent lines before> -> sets $got (yes when a new frame reached the
# controller's inbox) and $text (its alert); a `sent` log line is waited on
# until its frame lands, since the fake inbox writes it a moment later.
collect() {
  got="" text=""
  if [ "$(sent_lines)" -gt "$1" ] && wa_wait_frame "$inbox"; then got=yes; text=$(wa_text "$inbox"); fi
}
# run <name> <transcript-file> [stop_hook_active] -> sets $got and $text
# (whether a frame reached the controller's inbox, and its alert text)
run() {
  local name=$1 transcript=$2 active=${3:-false} out rc before
  rm -f "$inbox"/frames/[0-9]* "$tmp/prompt.called"; before=$(sent_lines)
  out=$(jq -n --arg t "$transcript" --argjson a "$active" '{hook_event_name:"Stop",session_id:"w",transcript_path:$t,stop_hook_active:$a}' \
        | HOME="$home" HERDR_PANE_ID="w2W:p1" PATH="$stubdir:$PATH" bash "$hook" 2>&1)
  rc=$?
  collect "$before"
  if [ -e "$tmp/prompt.called" ]; then echo "FAIL: $name — the herdr prompt call was called: $(cat "$tmp/prompt.called")"; fails=1; fi
  if [ "$rc" != 0 ]; then
    echo "FAIL: $name — want exit 0, got $rc"; echo "  out: $out"; fails=1
  fi
}
# expect_alert <name> [ticket]
expect_alert() {
  local name=$1 n=${2:-820}
  if [ "$got" = yes ] && printf '%s' "$text" | grep -q "worker #$n stopped without reporting" \
     && printf '%s' "$text" | grep -q 'skills-820'; then
    echo "PASS: $name"
  else
    echo "FAIL: $name — want an alert for #$n on the controller socket"; echo "  got: $got text: $text log: $(cat "$log" 2>/dev/null)"; fails=1
  fi
}
expect_none() {
  local name=$1
  if [ -z "$got" ]; then echo "PASS: $name"; else echo "FAIL: $name — want no prompt"; echo "  got: $got text: $text log: $(cat "$log" 2>/dev/null)"; fails=1; fi
}
# expect_reported <name> : a genuine `reported` verdict, stronger than
# expect_none — nothing sent AND no `not-sent` log line. A `silent` verdict
# whose delivery fails also sends nothing, so expect_none alone cannot tell a
# real report from a report the matching missed and the failed delivery then
# hid.
expect_reported() {
  local name=$1
  if [ -z "$got" ] && ! grep -q 'not-sent' "$log" 2>/dev/null; then
    echo "PASS: $name"
  else
    echo "FAIL: $name — want a genuine reported verdict (no prompt, no not-sent log line)"
    echo "  got: $got log: $(cat "$log" 2>/dev/null)"; fails=1
  fi
}
reset_log() { rm -f "$log"; }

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

# Subagents: a stop while one is out is a wait; a hand-back is not a new turn.
reset_log
t="$tmp/waiting.jsonl"
{ human "$brief"; send s1 "skills-b6"; ok s1; peer "fix the findings"; launch a1; launch a2; assistant_text "reviewers running"; } > "$t"
run "reviewers out" "$t"
expect_none "a stop while this turn's subagents are out does not alert"
{ handback a1; assistant_text "one of two back"; } >> "$t"
run "one reviewer back" "$t"
expect_none "a hand-back that leaves another subagent out does not alert"
{ notification '<task-notification><task-id>a2</task-id><status>failed</status></task-notification>'; assistant_text "all back, stopping"; } >> "$t"
run "all reviewers back" "$t"
expect_alert "once every subagent is back, a stop without a report alerts"

# A subagent launched as a teammate (Agent tool, status teammate_spawned,
# id under agent_id) is still out: a stop while it's out is a wait, not a
# silent stop (a worker was once falsely flagged silent on this shape).
reset_log
t="$tmp/teammate-waiting.jsonl"
{ human "$brief"; send s1 "skills-b6"; ok s1; peer "fix the findings"; teammate_launch tally-854; assistant_text "reviewer running"; } > "$t"
run "teammate reviewer out" "$t"
expect_none "a stop while a teammate-spawned subagent is out does not alert"
{ handback tally-854; assistant_text "back, stopping"; } >> "$t"
run "teammate reviewer back" "$t"
expect_alert "once the teammate-spawned subagent is back, a stop without a report alerts"

# The real teammate-return shape: the launched id is qualified
# (`tally-859@session-2b7ae693`), the report is a plain-text
# `<teammate-message teammate_id="tally-859">` with no `origin` field at
# all — not a hand-back. Once it lands, `$launched - $returned` must empty;
# otherwise this entry is stuck `waiting` forever and a later silent stop
# never alerts (a stuck-waiting failure hidden behind a benign verdict).
reset_log
t="$tmp/teammate-report.jsonl"
{ human "$brief"; send s1 "skills-b6"; ok s1; peer "fix the findings";
  teammate_launch tally-859@session-2b7ae693 tally-859;
  assistant_text "reviewer running"; } > "$t"
run "qualified teammate out" "$t"
expect_none "a stop while a qualified-id teammate is out does not alert"
{ teammate_report tally-859; assistant_text "reviewer reported back, stopping"; } >> "$t"
run "qualified teammate reported" "$t"
expect_alert "once the qualified-id teammate's report lands, a stop without a further report alerts"

reset_log
t="$tmp/handback-report.jsonl"
{ human "$brief"; launch a1; handback a1; send s1 "skills-b6"; ok s1; assistant_text "PR up"; } > "$t"
run "report after hand-back" "$t"
expect_none "a report sent after a hand-back covers the turn the hand-back did not restart"

# A background shell is out: the worker launched `just check-full` and went
# idle waiting for it.
reset_log
t="$tmp/bg-shell.jsonl"
{ human "$brief"; send s1 "skills-b6"; ok s1; peer "fix the findings"; work;
  bg_launch b06vc2csw; assistant_text "check-full running"; } > "$t"
run "background shell out" "$t"
expect_none "a stop while a background shell is out does not alert"
{ task_done b06vc2csw completed; assistant_text "check green, stopping"; } >> "$t"
run "background shell done" "$t"
expect_alert "once the background shell completes, a stop without a report alerts"

# A Monitor task is out. Its event notifications carry a `<task-id>` and no
# `<status>`: the monitor is still running, so an event is not its return.
reset_log
t="$tmp/monitor.jsonl"
{ human "$brief"; send s1 "skills-b6"; ok s1; peer "fix the findings"; work;
  monitor_launch boirnz0ok; assistant_text "watching the job"; } > "$t"
run "monitor out" "$t"
expect_none "a stop while a Monitor task is out does not alert"
{ monitor_event boirnz0ok; assistant_text "tick noted, still waiting"; } >> "$t"
run "monitor event" "$t"
expect_none "a Monitor event does not end the monitor, so the stop still does not alert"
{ task_done boirnz0ok completed; assistant_text "job done, stopping"; } >> "$t"
run "monitor ended" "$t"
expect_alert "once the monitor ends, a stop without a report alerts"

# A monitor the worker stopped itself is no longer outstanding — otherwise
# the entry sits `waiting` forever and no later silent stop ever alerts.
reset_log
t="$tmp/monitor-stopped.jsonl"
{ human "$brief"; send s1 "skills-b6"; ok s1; peer "fix the findings"; work;
  monitor_launch bq1w2e3r4; task_stop bq1w2e3r4; assistant_text "stopped watching"; } > "$t"
run "monitor stopped by the worker" "$t"
expect_alert "a monitor the worker stopped with TaskStop is not still outstanding"

# A Monitor timeout notification is the monitor stopping, not a tick: it must
# read as a finish, not a touch, or the launch it names stays outstanding
# across every later turn and a genuine silent stop never alerts.
reset_log
t="$tmp/monitor-timeout.jsonl"
{ human "$brief"; send s1 "skills-b6"; ok s1; peer "fix the findings"; work;
  monitor_launch bmto1; assistant_text "watching the job"; } > "$t"
run "monitor out" "$t"
expect_none "a stop while a Monitor task is out does not alert"
{ peer "status?"; monitor_timeout bmto1; assistant_text "noted, moving on"; } >> "$t"
run "monitor timed out this turn, nothing else touched it" "$t"
expect_alert "a timed-out Monitor's statusless notification does not keep the launch outstanding, so a silent stop alerts"

# The timeout fix has two mechanisms: excluding the timeout notification from
# $touched (what ends a launch from an EARLIER turn, via the outstanding()
# prefilter — witnessed above), and adding its id to $finished (what ends a
# launch from THIS turn, where $tasks_now already makes it outstanding
# regardless of $touched, so only $finished can remove it). Witness the
# second directly, or removing it alone stays invisible to every fixture
# above.
reset_log
t="$tmp/monitor-timeout-same-turn.jsonl"
{ human "$brief"; send s1 "skills-b6"; ok s1; peer "fix the findings"; work;
  monitor_launch bmto4; monitor_timeout bmto4; assistant_text "timed out, moving on"; } > "$t"
run "monitor launched and timed out in the same turn" "$t"
expect_alert "a same-turn Monitor timeout is removed via \$finished even though \$tasks_now already made it outstanding"

# The exact-marker requirement, the other direction: a live monitor whose
# tailed output merely mentions the timeout phrase in free text is still
# running, so the launch stays out and a stop is not silent.
reset_log
t="$tmp/monitor-timeout-mention.jsonl"
{ human "$brief"; send s1 "skills-b6"; ok s1; peer "fix the findings"; work;
  monitor_launch bmto2; assistant_text "watching the job"; } > "$t"
run "monitor out" "$t"
expect_none "a stop while a Monitor task is out does not alert"
{ peer "status?"; monitor_event_mentioning_timeout bmto2; assistant_text "noted, still watching"; } >> "$t"
run "monitor event mentioning the timeout phrase in free text, not the exact marker" "$t"
expect_none "a live monitor's own text merely mentioning the timeout phrase does not read as the monitor's own end"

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

# #1960 shape 1: a subagent's interim notice ("is waiting on its own
# background work", status completed) is not its hand-back; the subagent stays
# out until the real one.
reset_log
t="$tmp/interim-this-turn.jsonl"
{ human "$brief"; launch a1; interim a1; assistant_text "reviewer still working, waiting"; } > "$t"
run "interim notice, launch this turn" "$t"
expect_reported "an interim notice leaves the subagent out: a stop is a wait"
{ handback a1; assistant_text "back, stopping"; } >> "$t"
run "real hand-back after the interim notice" "$t"
expect_alert "once the real hand-back lands, a stop without a report alerts"

reset_log
t="$tmp/interim-earlier-turn.jsonl"
{ human "$brief"; send s1 "skills-b6"; ok s1; launch a1; peer "carry on"; interim a1; assistant_text "waiting"; } > "$t"
run "interim notice, launch from an earlier turn" "$t"
expect_reported "an interim notice is liveness evidence for an earlier-turn launch"

# #1960 shape 2: the worker's last send is an open request and the controller
# only held it ("wait: ... you're next"); ending the turn is waiting for "go".
reset_log
t="$tmp/held.jsonl"
{ human "$brief"; send_text s1 "skills-b6" "ready for seam"; ok s1;
  peer "wait: both slots are busy, you're next"; work; assistant_text "holding for go"; } > "$t"
run "ready for seam, held" "$t"
expect_reported "an open request answered only by a hold reads waiting"

reset_log
t="$tmp/question-held.jsonl"
{ human "$brief"; send_text s1 "skills-b6" "Which base do I use?"; ok s1;
  peer "wait: checking, you're next"; work; assistant_text "holding"; } > "$t"
run "question, held" "$t"
expect_reported "an unanswered question followed by a hold reads waiting"

reset_log
t="$tmp/seam-go.jsonl"
{ human "$brief"; send_text s1 "skills-b6" "ready for seam"; ok s1;
  peer "wait: both slots are busy, you're next"; peer "go"; work; assistant_text "ran, stopped with nothing out"; } > "$t"
run "ready for seam, answered go, then silent" "$t"
expect_alert "a request answered with go, then a stop with nothing sent, is silent"

reset_log
t="$tmp/question-ruled.jsonl"
{ human "$brief"; send_text s1 "skills-b6" "Which base do I use?"; ok s1;
  peer "use origin/main"; work; assistant_text "done, stopped"; } > "$t"
run "question, ruled, then silent" "$t"
expect_alert "a question answered with a ruling, then a stop with nothing sent, is silent"

reset_log
t="$tmp/non-request.jsonl"
{ human "$brief"; send_text s1 "skills-b6" "PR up: https://x/pull/1"; ok s1;
  peer "wait: reviewing"; work; assistant_text "stopped"; } > "$t"
run "report that is not a request, then a hold" "$t"
expect_alert "a hold after a report that asked for nothing does not read waiting"

# Answers that merely start with "wait"/"hold", a reply the hook cannot see,
# and no reply at all are not holds (review C1-C3, C5, P1, P3).
reset_log
t="$tmp/ready-human-go.jsonl"
{ human "$brief"; send_text s1 "skills-b6" "ready for seam"; ok s1; human "go"; work; assistant_text "ran, stopped"; } > "$t"
run "ready for seam, answered by a human prompt" "$t"
expect_alert "a human-prompt answer is not a hold: the stop is silent"

reset_log
t="$tmp/question-no-reply.jsonl"
{ human "$brief"; send_text s1 "skills-b6" "Which base do I use?"; ok s1; human "continue"; work; work; assistant_text "stopped"; } > "$t"
run "question, no controller reply at all" "$t"
expect_alert "an open request with no controller message since is not a hold"

for reply in "Wait, no: use origin/main and rebuild" "hold off: fix the lint first, then report" "slot free, you're next: go" "wait: slot is free now, go ahead"; do
  reset_log
  t="$tmp/answer-like-hold.jsonl"
  { human "$brief"; send_text s1 "skills-b6" "ready for seam"; ok s1; peer "$reply"; work; assistant_text "stopped"; } > "$t"
  run "answer shaped like a hold: $reply" "$t"
  expect_alert "a controller answer that merely opens with wait/hold is not a hold: $reply"
done

reset_log
t="$tmp/hold-then-human.jsonl"
{ human "$brief"; send_text s1 "skills-b6" "ready for seam"; ok s1; peer "wait: both slots are busy, you're next";
  human "carry on"; work; assistant_text "stopped"; } > "$t"
run "hold, then a human prompt" "$t"
expect_alert "a human prompt after the hold ends the hold"

reset_log
t="$tmp/request-mentioned.jsonl"
{ human "$brief"; send_text s1 "skills-b6" "Seam green (was ready for seam at 3pm), PR up"; ok s1;
  peer "wait: reviewing, you're next"; work; assistant_text "stopped"; } > "$t"
run "report that only mentions ready for seam" "$t"
expect_alert "a report mentioning the phrase mid-text is not an open request"

reset_log
t="$tmp/request-then-report.jsonl"
{ human "$brief"; send_text s1 "skills-b6" "ready for seam"; ok s1; send_text s2 "skills-b6" "PR up: https://x/pull/1"; ok s2;
  peer "wait: reviewing, you're next"; work; assistant_text "stopped"; } > "$t"
run "request, then a later plain report, then a hold" "$t"
expect_alert "only the last delivered send decides: a later plain report is no open request"

# #2226 shape 1: a controller message arrives while a background shell from an
# earlier turn runs, and the worker answers without touching it. A running
# shell holds its task output file open for writing, which is read off /proc.
# bg_launch_out <task-id> <output-file> : bg_launch whose result names the
# output file, in the harness's own words.
bg_launch_out() { printf '{"type":"assistant","message":{"role":"assistant","content":[{"type":"tool_use","id":"tu-%s","name":"Bash","input":{"command":"./e2e.sh","run_in_background":true}}]}}\n' "$1"
  printf '{"type":"user","message":{"role":"user","content":[{"type":"tool_result","tool_use_id":"tu-%s","content":"Command running in background with ID: %s. Output is being written to: %s. You will be notified when it completes."}]},"toolUseResult":{"stdout":"","stderr":"","backgroundTaskId":"%s"}}\n' "$1" "$1" "$2" "$1"; }
# holding <fd> <file> : waits until $held_pid has its redirect open, which
# happens after the fork returns.
holding() { for _ in $(seq 100); do [ "$(readlink "/proc/$held_pid/fd/$1")" = "$2" ] && return 0; sleep 0.05; done
  echo "FAIL: pid $held_pid never opened $2"; fails=1; }
reset_log
mkdir -p "$tmp/tasks"; held="$tmp/tasks/bheld1.output"
sleep 60 > "$held" & held_pid=$!; holding 1 "$held"
t="$tmp/bg-held.jsonl"
{ human "$brief"; bg_launch_out bheld1 "$held"; assistant_text "the suite is running";
  peer "the gate passed; message me when the run ends"; work; assistant_text "the run is still going"; } > "$t"
run "message while an earlier-turn shell runs" "$t"
expect_reported "an earlier-turn background shell still writing its output file is out (#2226)"
# A reader of the file is not the shell: only a writer is.
kill "$held_pid"; wait "$held_pid" 2>/dev/null
reset_log
sleep 60 < "$held" & held_pid=$!; holding 0 "$held"
run "only a reader holds the output file" "$t"
expect_alert "an output file that is only being read holds no stop"
kill "$held_pid"; wait "$held_pid" 2>/dev/null
reset_log
run "nobody holds the output file" "$t"
expect_alert "an earlier-turn background shell nobody is writing for does not hold a silent stop"
reset_log
sleep 60 > "$held" & held_pid=$!; holding 1 "$held"
# C1: a shell that stays up for good (a dev server) is carried across one
# controller message, not every later one.
t2="$tmp/bg-held-twice.jsonl"
{ cat "$t"; peer "one more thing: what is the sha?"; work; assistant_text "answered in my pane"; } > "$t2"
run "a second message after the launch turn" "$t2"
expect_alert "a held shell launched before the previous turn does not hold a silent stop (#2226)"
# C7: a harness that names the path in the result's own field.
t3="$tmp/bg-held-field.jsonl"
{ human "$brief"; bg_launch bheld1 | sed "s|\"backgroundTaskId\"|\"backgroundOutputPath\":\"$held\",&|"; assistant_text "running";
  peer "status?"; work; assistant_text "still going"; } > "$t3"
reset_log
run "output path in the result field" "$t3"
expect_reported "the launch result's backgroundOutputPath field names the output file too (#2226)"
reset_log
{ task_done bheld1 completed; assistant_text "ended, stopping"; } >> "$t"
run "finished shell with a process left on the file" "$t"
expect_alert "a shell with a terminal notification is finished even if a child still holds the file"
kill "$held_pid"; wait "$held_pid" 2>/dev/null

# #2226 shape 2: the controller said it would write again, and the worker ends a
# turn a background notice woke.
promise="Got your PR up. Merge order: PR #1051 lands first. When I tell you #1051 has landed, merge origin/main and send PR up again. Until then, stay idle."
reset_log
t="$tmp/promised.jsonl"
{ human "$brief"; send_text s1 "skills-b6" "PR up: https://x/pull/1085"; ok s1; peer "$promise";
  notification "<task-notification><task-id>bx</task-id><status>completed</status></task-notification>"; work; assistant_text "idle until you say #1051 landed"; } > "$t"
run "controller promised to write" "$t"
expect_reported "a worker the controller promised to write to is waiting (#2226)"
{ peer "#1051 has landed on main. Go ahead: merge origin/main."; work; assistant_text "stopped"; } >> "$t"
run "the promised message arrived, then silent" "$t"
expect_alert "once the promised message arrives, a stop without a report alerts"
reset_log
t="$tmp/promised-with-work.jsonl"
{ human "$brief"; send_text s1 "skills-b6" "PR up: https://x/pull/1085"; ok s1; peer "Fix the lint and send PR up again. When I tell you #1051 has landed, merge main."; work; assistant_text "stopped"; } > "$t"
run "a promise beside work asked for now" "$t"
expect_alert "a promise with no instruction to stay idle does not hide a silent stop"
reset_log
t="$tmp/idle-no-promise.jsonl"
{ human "$brief"; send_text s1 "skills-b6" "PR up: https://x/pull/1085"; ok s1; peer "Push the fix. Until then, stay idle."; work; assistant_text "stopped"; } > "$t"
run "stay idle with no promise to write" "$t"
expect_alert "an instruction to stay idle with no promise to write does not hide a silent stop"
reset_log
t="$tmp/promised-unreported.jsonl"
{ human "$brief"; peer "$promise"; work; assistant_text "stopped"; } > "$t"
run "promise, but the worker never reported" "$t"
expect_alert "a promise does not hide a worker that never sent anything"

# #2226 shape 3: the controller said the PR is merged and to go idle, and the
# worker ran a check first.
closed="#1344: merged as 86956bd after a green seam rerun, and #1344 is closed. Nothing of yours is outstanding. Go idle and I'll run merge-cleanup."
for msg in "$closed" "PR #1077 merged into spec-968 as 1083314. You have no open questions from me; end your turn so I can run merge-cleanup."; do
  reset_log
  t="$tmp/merged.jsonl"
  { human "$brief"; send_text s1 "skills-b6" "PR up: https://x/pull/1351"; ok s1; peer "$msg"; work; assistant_text "confirmed, going idle"; } > "$t"
  run "released after merge: $msg" "$t"
  expect_reported "a worker told its PR is merged and to stop may check first (#2226): ${msg:0:30}"
done
reset_log
t="$tmp/released-unreported.jsonl"
{ human "$brief"; peer "$closed"; work; assistant_text "stopped"; } > "$t"
run "released, but the worker never reported" "$t"
expect_alert "a release does not hide a worker that never sent anything"
for msg in "PR #1051 merged as 903cc70. Merge origin/main and send PR up again." \
           "Merged as 86956bd. Don't go idle yet: remove your run folders first." \
           "Go idle once you have pushed the fix."; do
  reset_log
  t="$tmp/not-released.jsonl"
  { human "$brief"; send_text s1 "skills-b6" "PR up: https://x/pull/1351"; ok s1; peer "$msg"; work; assistant_text "stopped"; } > "$t"
  run "not a release: $msg" "$t"
  expect_alert "a message that is not both a merge notice and a release still alerts: ${msg:0:40}"
done

# An id with no liveness evidence since the turn start is not out, and that bound is load-bearing: 45% of
# real background tasks never emit a terminal notification, so a set carried
# across turns would let one stale id hold the verdict at `waiting` for the
# rest of the session and the alert would never fire again (see
# docs/research/2026-09-19-background-task-terminal-states.md). The price is
# the case below: a job that never finished does not cover a later stop
# unless something since the turn start names it (the tests further down).
reset_log
t="$tmp/bg-across-turns.jsonl"
{ human "$brief"; bg_launch bnever1; assistant_text "check-full running"; } > "$t"
run "background shell out" "$t"
expect_none "a stop while a background shell is out does not alert"
{ peer "new task: fix the flaky test"; work; assistant_text "fixed it"; } >> "$t"
run "stale never-finished job" "$t"
expect_alert "a never-terminated job does not suppress a later genuine silent stop"

# Liveness evidence: a launch from an earlier turn stays out across an
# inbound message only while something since the turn start names its id.
reset_log
t="$tmp/bg-polled.jsonl"
{ human "$brief"; bg_launch bpoll1; assistant_text "check-full running"; peer "status?"; task_poll bpoll1; assistant_text "still running"; } > "$t"
run "background shell polled" "$t"
expect_none "a background shell launched last turn and polled since the turn start is still out"

reset_log
t="$tmp/monitor-evented.jsonl"
{ human "$brief"; monitor_launch bmon1; assistant_text "watching"; peer "status?"; monitor_event bmon1; assistant_text "tick"; } > "$t"
run "monitor event this turn" "$t"
expect_none "a monitor launched last turn with an event since the turn start is still out"

reset_log
t="$tmp/reviewer-across-message.jsonl"
{ human "$brief"; launch r1; assistant_text "reviewer running"; peer "status?"; task_poll r1; assistant_text "still out"; } > "$t"
run "reviewer polled across a message" "$t"
expect_none "a subagent launched last turn and polled since the turn start is still out"

reset_log
t="$tmp/reviewer-untouched.jsonl"
{ human "$brief"; launch r2; assistant_text "reviewer running"; peer "status?"; assistant_text "noted"; } > "$t"
run "reviewer with no evidence" "$t"
expect_alert "a subagent launched last turn and untouched since the turn start does not suppress a silent stop"

reset_log
t="$tmp/polled-then-done.jsonl"
{ human "$brief"; bg_launch bpoll2; peer "status?"; task_done bpoll2 completed; task_poll bpoll2; assistant_text "done"; } > "$t"
run "polled after it finished" "$t"
expect_alert "a polled task that already reached a terminal state is not out"

reset_log
t="$tmp/mention-only.jsonl"
{ human "$brief"; launch a0037b86e988b4825; assistant_text "reviewer running"; peer "status?";
  bash_cmd "grep -c a0037b86e988b4825 .scratch/agents.log"; assistant_text "noted"; } > "$t"
run "id mentioned in a command" "$t"
expect_alert "an id that only appears in a command is not evidence of life"

reset_log
t="$tmp/peer-mention.jsonl"
{ human "$brief"; launch a0037b86e988b4826; assistant_text "reviewer running"; peer "is a0037b86e988b4826 still out?"; assistant_text "noted"; } > "$t"
run "id named in a peer message" "$t"
expect_alert "an id a peer message names is not evidence of life"

reset_log
t="$tmp/id-prefix.jsonl"
{ human "$brief"; bg_launch b0kjm5mmm; bg_launch b0kjm5mmmX; assistant_text "two out"; peer "status?";
  task_done b0kjm5mmmX completed; task_poll b0kjm5mmmX; assistant_text "one done"; } > "$t"
run "id that prefixes another" "$t"
expect_alert "polling one id does not keep an id it is a prefix of out"

# The resolution sets are read over the whole transcript: an id that ended in
# an earlier turn stays ended when a later poll names it.
reset_log
t="$tmp/handed-back-earlier.jsonl"
{ human "$brief"; launch r3; handback r3; peer "status?"; task_poll r3; assistant_text "back already"; } > "$t"
run "subagent handed back last turn, polled this turn" "$t"
expect_alert "a subagent handed back in an earlier turn is not out because it was polled"

reset_log
t="$tmp/teammate-reported-earlier.jsonl"
{ human "$brief"; teammate_launch tally-900@session-2b7ae693 tally-900; teammate_report tally-900; peer "status?";
  task_poll tally-900; assistant_text "reported already"; } > "$t"
run "teammate reported last turn, polled this turn" "$t"
expect_alert "a teammate that reported in an earlier turn is not out because it was polled"

reset_log
t="$tmp/finished-earlier.jsonl"
{ human "$brief"; bg_launch bfin1; task_done bfin1 completed; peer "status?"; task_poll bfin1; assistant_text "finished already"; } > "$t"
run "task finished last turn, polled this turn" "$t"
expect_alert "a task that finished in an earlier turn is not out because it was polled"

reset_log
t="$tmp/poll-denied.jsonl"
{ human "$brief"; bg_launch bden1; assistant_text "check-full running"; peer "status?"; task_poll_denied bden1; assistant_text "asking in my pane"; } > "$t"
run "poll denied" "$t"
expect_alert "a denied poll is not evidence of life"

reset_log
t="$tmp/poll-errored.jsonl"
{ human "$brief"; launch r4; assistant_text "reviewer running"; peer "status?"; task_poll_errored r4; assistant_text "gone?"; } > "$t"
run "poll errored" "$t"
expect_alert "a poll that errored is not evidence of life"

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

# A hook on this path exits without reading stdin, so the event is fed by
# here-string: a piped writer dies of SIGPIPE and pipefail reports 141 (#2507).
# The padding, past the pipe buffer, makes a reintroduced pipe fail every time.
# A deployment missing the sibling lib (install.sh once linked the hook but
# not worker-alert-lib.sh) must fail loud, not join the "not a worker
# transcript" exit 0 via a bare command-not-found on stderr — that would be
# defect class 1 one layer up from the bug this hook exists to catch.
reset_log
nolib="$tmp/nolib"; mkdir -p "$nolib"; cp "$hook" "$nolib/"
event=$(jq -n --arg t "$t" '{hook_event_name:"Stop",session_id:"w",transcript_path:$t,stop_hook_active:false,pad:("x" * 200000)}')
out=$(HOME="$home" HERDR_PANE_ID="w2W:p1" PATH="$stubdir:$PATH" bash "$nolib/$(basename "$hook")" 2>&1 <<<"$event")
rc=$?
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
event=$(jq -n --arg t "$t" '{hook_event_name:"Stop",session_id:"w",transcript_path:$t,stop_hook_active:false,pad:("x" * 200000)}')
out=$(HOME="$home" HERDR_PANE_ID="w2W:p1" PATH="$stubdir:$PATH" bash "$partial/$(basename "$hook")" 2>&1 <<<"$event")
rc=$?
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
event=$(jq -n --arg t "$t" '{hook_event_name:"Stop",session_id:"w",transcript_path:$t,stop_hook_active:false,pad:("x" * 200000)}')
out=$(HOME="$home" HERDR_PANE_ID="w2W:p1" PATH="$stubdir:$PATH" bash "$partial/$(basename "$hook")" 2>&1 <<<"$event")
rc=$?
if [ "$rc" = 0 ] && grep -q $'lib-missing\tnot-sent.*worker_alert_deliver' "$log" 2>/dev/null; then
  echo "PASS: a lib without worker_alert_deliver is named as the missing symbol"
else
  echo "FAIL: lib without worker_alert_deliver — rc $rc, log: $(cat "$log" 2>/dev/null), out: $out"; fails=1
fi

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

# #1945: a spec run waiting on the workers it dispatched is not stopped.
reset_log
t="$tmp/spec-wait.jsonl"
{ human "$brief"; dispatch skills-985; dispatch skills-986; work; assistant_text "workers out, ending the turn"; } > "$t"
agents_live skills-985 skills-986
run "workers out, stop 1" "$t"
expect_reported "a spec run with two dispatched workers still live does not alert"
for k in 2 3 4 5; do
  { peer_from "uds:/run/w.sock" "skills-985" "job: 4 cores"; assistant_text "noted $k"; } >> "$t"
  run "workers out, stop $k" "$t"
  expect_reported "stop $k of the same wait stays silent while a worker is live"
done
agents_live skills-986
run "one worker left" "$t"
expect_reported "one dispatched worker still live keeps the wait"
agents_live
{ assistant_text "all landed, nothing sent"; } >> "$t"
run "every worker landed" "$t"
expect_alert "the same transcript with every worker gone and no report alerts"

# An unreadable agent list names nobody alive: judged as before, silent.
reset_log
printf 'not json\n' > "$tmp/agent-list.json"
run "agent list unreadable" "$t"
if grep -qE $'\t(not-sent|sent)\t' "$log"; then echo "PASS: an unreadable herdr list does not hold a stop as a wait (the alert was attempted)"
else echo "FAIL: an unreadable herdr list held the stop as a wait — log: $(cat "$log" 2>/dev/null)"; fails=1; fi
printf '%s\n' "$agents_ok" > "$tmp/agent-list.json"

# #1945 evidence shapes: a dispatch saved as an error string with `[n] `-prefixed
# lines still names its worker.
reset_log
t="$tmp/spec-wait-error.jsonl"
{ human "$brief"; dispatch_error skills-986; assistant_text "worker out, ending the turn"; } > "$t"
agents_live skills-986
run "error-shaped dispatch, worker live" "$t"
expect_reported "a dispatch report saved as an error string with [n] prefixes names a live worker"

# Only a dispatch report names workers; another command's `agent:` line does not.
reset_log
t="$tmp/not-dispatch.jsonl"
{ human "$brief"; not_dispatch skills-985; assistant_text "no workers"; } > "$t"
agents_live skills-985
run "agent line outside a dispatch report" "$t"
expect_alert "an \`agent:\` line outside an implement-dispatch report holds no stop"

# A live agent whose name merely starts with the dispatched one is not it.
reset_log
t="$tmp/prefix-name.jsonl"
{ human "$brief"; dispatch skills-98; assistant_text "landed"; } > "$t"
agents_live skills-985
run "dispatched name is a prefix of a live one" "$t"
expect_alert "a live agent skills-985 does not keep a landed skills-98 counted as out"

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

# #1945: controller drain is no session; the hook skips it and says so once.
reset_log
drain_brief=${brief//skills-b6/drain}
t="$tmp/drain.jsonl"
{ human "$drain_brief"; work; assistant_text "PR up, going idle"; } > "$t"
run "drain stop 1" "$t"
expect_none "a worker under controller drain sends no delivery attempt"
assistant_text "second stop" >> "$t"
run "drain stop 2" "$t"
expect_none "a second stop under drain still sends nothing"
if [ "$(grep -c 'drain watches the pane' "$log")" = 1 ] && ! grep -q 'not-sent' "$log"; then
  echo "PASS: drain leaves one log line saying drain watches the pane"
else
  echo "FAIL: drain log line — $(cat "$log" 2>/dev/null)"; fails=1
fi

# #2220: a heavy `/implement` worker under drain that stops with nothing
# running, no open PR and its ticket open is sent back once. Each case below
# is one condition of that rule away from the blocked one.
ws="$tmp/ws"; jobs="$tmp/jobs"
git init -q -b implement-820 "$ws"; mkdir -p "$ws/.scratch" "$jobs"
cat > "$stubdir/gh" <<STUB
#!/usr/bin/env bash
echo "\$PWD \$*" >> "$tmp/gh.called"
case "\$1 \$2" in
  "pr list") cat "$tmp/gh-prs" ;;
  "issue view") cat "$tmp/gh-issue-\$3" 2>/dev/null || cat "$tmp/gh-issue" ;;
esac
STUB
chmod +x "$stubdir/gh"
# drain's own prompt, from drain itself: the hook tells it from a person's.
nudge=$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); from drain_work import *; print(nudge_text("idle",0,"ticket"))' "$here/../../../drain")
# drain_case <transcript> [stop_hook_active] [cwd] -> sets $out (the hook's stdout)
drain_case() {
  rm -f "$tmp/gh.called"
  out=$(jq -n --arg t "$1" --arg c "${3:-$ws}" --argjson a "${2:-false}" \
        '{hook_event_name:"Stop",session_id:"w",transcript_path:$t,cwd:$c,stop_hook_active:$a}' \
      | HOME="$home" HERDR_PANE_ID="w2W:p1" DRAIN_JOBS_DIR="$jobs" PATH="$stubdir:$PATH" bash "$hook" 2>"$tmp/err")
  rc=$?
  [ "$rc" = 0 ] || { echo "FAIL: the hook exited $rc: $(cat "$tmp/err")"; fails=1; }
}
drain_reset() { reset_log; echo 0 > "$tmp/gh-prs"; echo OPEN > "$tmp/gh-issue"; }
expect_block() {
  if jq -e '.decision == "block" and (.reason | test("no open PR"))' >/dev/null 2>&1 <<<"$out"; then echo "PASS: $1"
  else echo "FAIL: $1 — want a block naming the missing PR, got: $out; log: $(cat "$log" 2>/dev/null)"; fails=1; fi
}
expect_pass() {
  if [ -z "$out" ]; then echo "PASS: $1"; else echo "FAIL: $1 — want no output, got: $out"; fails=1; fi
}
q="$tmp/drain-question.jsonl"
{ human "$drain_brief"; work; assistant_text "Decision for Chris: which one?"; } > "$q"

drain_reset; drain_case "$q"
expect_block "a drain worker that stops on a question with no PR is sent back"
if grep -qF "$ws pr list --head implement-820 --state open" "$tmp/gh.called"; then echo "PASS: the PR is looked up by branch, in the workspace"
else echo "FAIL: PR lookup — $(cat "$tmp/gh.called" 2>/dev/null)"; fails=1; fi
assistant_text "blocked: the step was denied" >> "$q"; drain_case "$q"
expect_pass "the same session is sent back once only"

drain_reset; echo 1 > "$tmp/gh-prs"; drain_case "$q"
expect_pass "a drain worker with its PR up stops"
drain_reset; echo CLOSED > "$tmp/gh-issue"; drain_case "$q"
expect_pass "a drain worker whose ticket is closed stops"
if grep -q 'not-checked' "$log"; then echo "FAIL: a closed ticket read as unreadable: $(cat "$log")"; fails=1; else echo "PASS: a closed ticket is read as closed"; fi
drain_reset; : > "$tmp/gh-prs"; drain_case "$q"
expect_pass "an unreadable PR list does not hold the worker"
if grep -q 'not-checked' "$log"; then echo "PASS: an unreadable PR list is logged"; else echo "FAIL: unreadable PR list left no log line"; fails=1; fi
drain_reset; : > "$tmp/gh-issue"; drain_case "$q"
expect_pass "an unreadable ticket state does not hold the worker"
drain_reset; drain_case "$q" true
expect_pass "a stop already continued by a hook is not held again"

drain_reset; : > "$log"; chmod a-w "$log"; drain_case "$q"
expect_pass "a log that cannot take the mark holds nobody"
rm -f "$log"
printf '#!/bin/sh\nexit 1\n' > "$stubdir/python3"; chmod +x "$stubdir/python3"
drain_reset; drain_case "$q"; rm -f "$stubdir/python3"
expect_pass "live jobs that cannot be read hold nobody"
if grep -q 'live jobs could not be read' "$log"; then echo "PASS: unreadable live jobs are logged"; else echo "FAIL: unreadable live jobs left no log line"; fails=1; fi

# A clump is judged by all its tickets, as drain judges it.
t="$tmp/drain-clump.jsonl"
{ human "${drain_brief/820 --tier/820 821 --tier}"; work; assistant_text "which one?"; } > "$t"
drain_reset; echo CLOSED > "$tmp/gh-issue"; echo OPEN > "$tmp/gh-issue-821"; drain_case "$t"
expect_block "a clump with a later ticket still open is sent back"
echo CLOSED > "$tmp/gh-issue-821"; drain_reset; echo CLOSED > "$tmp/gh-issue"; drain_case "$t"
expect_pass "a clump whose tickets are all closed stops"
rm -f "$tmp/gh-issue-821"

# Someone typing in the pane reads what it says.
t="$tmp/drain-attended.jsonl"
{ human "$drain_brief"; work; human "what do you think of option 2?"; assistant_text "I would take it. Shall I?"; } > "$t"
drain_reset; drain_case "$t"
expect_pass "a worker someone is talking to is not held"

t="$tmp/drain-light.jsonl"
{ human "${drain_brief/--tier heavy/--tier light}"; work; assistant_text "landed"; } > "$t"
drain_reset; drain_case "$t"
expect_pass "a light-tier worker, which lands with no PR, stops"
t="$tmp/drain-spec.jsonl"
{ human '<command-message>implement-spec</command-message>\n<command-name>/implement-spec</command-name>\n<command-args>820 --slots 5 --controller \"drain\"</command-args>'; work; assistant_text "waiting for Chris to merge"; } > "$t"
drain_reset; drain_case "$t"
expect_pass "a spec run stops: its blockers are other tickets and merges"

# Waiting stays waiting (#2088): a subagent, a background shell, and a job-run
# job that outlived the background shell that launched it.
t="$tmp/drain-subagent.jsonl"
{ human "$drain_brief"; launch ag1; assistant_text "ending the turn until the axis returns"; } > "$t"
drain_reset; drain_case "$t"
expect_pass "a drain worker waiting on a subagent stops"
human "$nudge" >> "$t"; assistant_text "the axis is still out" >> "$t"
drain_case "$t"
expect_pass "a subagent launched before drain's prompt is still waited on after it"
handback ag1 >> "$t"; assistant_text "which one?" >> "$t"; drain_case "$t"
expect_block "the same worker is sent back once the subagent has returned"
t="$tmp/drain-bg.jsonl"
{ human "$drain_brief"; bg_launch b1; assistant_text "the seam is running"; } > "$t"
drain_reset; drain_case "$t"
expect_pass "a drain worker waiting on a background shell stops"
task_done b1 >> "$t"; assistant_text "only the launcher exited" >> "$t"
mkdir -p "$jobs/sweep"
(cd "$ws" && exec -a job-run-sweep sleep 60) & job_pid=$!
echo "$job_pid" > "$jobs/sweep/pid"
for _ in $(seq 100); do grep -q job-run "/proc/$job_pid/cmdline" 2>/dev/null && break; sleep 0.05; done
drain_reset; drain_case "$t"
expect_pass "a drain worker whose job-run job is alive in its workspace stops"
drain_reset; drain_case "$t" false "$ws/.scratch"
expect_pass "a job in the workspace root counts when the session sits below it"
kill "$job_pid"; wait "$job_pid" 2>/dev/null
drain_reset; drain_case "$t"
expect_block "the same worker is sent back once the job is gone"

git -C "$ws" symbolic-ref HEAD refs/heads/other
drain_reset; drain_case "$q"
expect_pass "a cwd on another branch does not hold the worker"
if grep -q 'not-checked' "$log"; then echo "PASS: a cwd on another branch is logged"; else echo "FAIL: a cwd on another branch left no log line"; fails=1; fi

[ "$fails" = 0 ] && echo "ALL PASS" || { echo "FAILURES"; exit 1; }
