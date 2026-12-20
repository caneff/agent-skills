#!/usr/bin/env bash
# Contract test for worker-stop-alert.sh: under controller
# `drain`, no alert, and a silent stop with no PR is held once.
# Runs offline; no real session is touched.
# Run: bash flow/claude/hooks/worker-stop-drain.test.sh
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/worker-stop-alert-testlib.sh"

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
grep -q job-run "/proc/$job_pid/cmdline" 2>/dev/null || { echo "FAIL: the job-run-sweep process never took its name"; fails=1; }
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
