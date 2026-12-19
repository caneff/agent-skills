#!/usr/bin/env bash
# Contract test for worker-stop-alert.sh: a stop while
# a subagent, background shell or Monitor is out is a wait.
# Runs offline; no real session is touched.
# Run: bash flow/claude/hooks/worker-stop-outstanding.test.sh
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/worker-stop-alert-testlib.sh"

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

[ "$fails" = 0 ] && echo "ALL PASS" || { echo "FAILURES"; exit 1; }
