#!/usr/bin/env bash
# Contract test for worker-stop-alert.sh: a worker waiting
# on its controller or on workers it dispatched is not silent.
# Runs offline; no real session is touched.
# Run: bash flow/claude/hooks/worker-stop-waiting.test.sh
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/worker-stop-alert-testlib.sh"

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

[ "$fails" = 0 ] && echo "ALL PASS" || { echo "FAILURES"; exit 1; }
