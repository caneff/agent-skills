# shellcheck shell=bash
# Shared fixtures for the worker-stop-alert.sh suites: the scratch HOME, the
# stubs, the transcript builders and the assertions. Sourced, not run.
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
# bg_launch_out <task-id> <output-file> : bg_launch whose result names the
# output file, in the harness's own words.
bg_launch_out() { printf '{"type":"assistant","message":{"role":"assistant","content":[{"type":"tool_use","id":"tu-%s","name":"Bash","input":{"command":"./e2e.sh","run_in_background":true}}]}}\n' "$1"
  printf '{"type":"user","message":{"role":"user","content":[{"type":"tool_result","tool_use_id":"tu-%s","content":"Command running in background with ID: %s. Output is being written to: %s. You will be notified when it completes."}]},"toolUseResult":{"stdout":"","stderr":"","backgroundTaskId":"%s"}}\n' "$1" "$1" "$2" "$1"; }
# holding <fd> <file> : waits until $held_pid has its redirect open, which
# happens after the fork returns.
holding() { for _ in $(seq 100); do [ "$(readlink "/proc/$held_pid/fd/$1")" = "$2" ] && return 0; sleep 0.05; done
  echo "FAIL: pid $held_pid never opened $2"; fails=1; }
