#!/usr/bin/env bash
# The witness check (references/witness.md): ONE mutation per call,
# given by flags, applied as one literal string replacement in its own throwaway git worktree,
# its covering command run there, and the outcome reported under its id. An unreached mutation
# is reported `unknown`, never as a pass. This is the only way to run a mutation (#1708): no
# `mutate` file to write, no hand-made worktree, no hand-written ledger row.
#
#   witness-check.sh --worktree <reviewed tree> --id <id> --test <command>
#                    (--file <path> --old <string> --new <string> | --patch <file>)
#                    (--repo <repo> --ticket <n> [--round <k>] [--ledger <path>] | --no-ledger)
#                    [--slots <k>] [--baseline-seconds <s> | --timeout <s>]
#                    [--memory <size>] [--await-memory <s>]
#                    [--with-working-tree] [--call-site | --worker [--tokens <in,out,cache_write,cache_read>]]
#
# `--file` is a path inside the reviewed tree (relative, tracked at HEAD); `--old` is replaced by
# `--new` once, literally: bytes only, no regex, no escapes, no shell, no newline stripped. `--old`
# that does not occur exactly once in HEAD's copy of the file (overlapping occurrences count) is
# refused with exit 2 before any worktree exists and writes no ledger row. `--new ''` deletes.
# `--patch <file>` is the same one mutation as a unified diff (`git apply` at HEAD, for
# mutation-audit/witness.sh); one that does not apply is `unknown`. `--test` is a shell
# command, run as a `bash -o pipefail` script from the witness's top level, for the covering
# suite only. Several mutations are several calls (loop in your own shell; `--slots` bounds
# how many run at once).
#
# `--with-working-tree` builds the witness from the reviewed tree as it stands, uncommitted edits
# and untracked files included (but not `.scratch/`), instead of from HEAD alone: for a fan-out
# sub-worker (implement/briefs/fanout-worker.md), which cannot commit. `--old` is then counted
# in the working file, not HEAD's copy, and the file need not be tracked.
#
# `--call-site` types the ledger row call-site-mutation instead of witness-mutation, and `--worker`
# worker-mutation (a worker's own mutations, implement/SKILL.md § Build); not both. The outcome of every row is
# this script's own, from the covering command's exit status, never a hand `--outcome` (#1969).
# Each row also records the mutated file and the sha256 of `--old` (a `--patch` has neither: its
# target reads unknown), so a reviewer's green at a target the worker already showed red joins,
# and the covering output, from which the row names a red's failing test (#2114). `--worker
# --tokens` records the worker's token cost for its mutation pass; without it that reads unknown.
#
# The setup a fresh witness gets first (`node_modules`, `uv sync`, uncommitted edits) is
# witness-setup.sh's, with its reasons.
#
# A Python load failure is `unknown` too (#2325), with or without
# `node_modules`: the run failed, a line of its output starts with
# `ModuleNotFoundError` or `ImportError` (after pytest's `E`, if any), and no
# line shows an assertion that fired (`FAIL:`, `AssertionError`, pytest's
# `E assert`). With one, it stays `red`: the traceback may be a child's.
# `ledger_fields.py`'s `_LOAD_FAILURE_RE` is wider on purpose: it only declines
# to name a failing test, while this changes the outcome.
#
# The outcome is the covering command's own exit status, `pipefail` set: a command piped
# through `tail` reports the test's status, not the filter's (#1969). A reader that exits
# early (`head`, `grep -q`) can SIGPIPE the test: status 141 reads `unknown`; write the
# output to a file instead. A command that fails having printed nothing (`grep -q`, `cmp -s`) has
# no message to read and is `unknown` too: make it print.
#
# The covering command's suite runs under a time limit (#1854); witness.md *The time
# limit* gives the reason. `--baseline-seconds <s>` (the unmutated run's own
# time) sets it to 3x that, 60 s at least; with neither flag it is 240 s, said
# in the output; `--timeout <s>` sets it outright, and not with a baseline. A
# mutant that reached its suite and hit the limit reads `red (timeout)`, its
# ledger row is `red` with `timeout: true`, and its process group is killed.
#
# It also runs under a memory cap (#2904): `flow/bin/job-run --memory`, 4G unless `--memory
# <n>M|<n>G` (up to 7 digits, job-run's limit) says otherwise, with no user-bus address so a
# browser it starts stays inside the cap (#2896). A mutant the cap kills is rerun unmutated
# under the same cap: if that run stays under it, the mutant reads `red (oom)` and its ledger
# row is `red` with `oom: true`; if the unmutated suite goes over too, the cap says nothing about
# the mutant, so the check stops with exit 5, naming the cap, and writes no row. A suite that
# job-run's admission will not fit waits for memory up to `--await-memory` seconds (120 unless
# given), then reads `unknown (no memory)`; one job-run refuses for another reason (no cap can be
# applied), or whose kill job-run could not attribute to the cap, reads `unknown`.
#
# Calls run alone or side by side: each takes one of `k` slots, a flock on a file under
# `~/.cache/agent-reviews/.witness-slots/`, and waits for one rather than refusing. `k` is a third of
# the box's headroom under the agent cap, 4 at most and 1 when the working agents cannot be
# counted, lowered to `--slots` when that is smaller; a waiting call counts again every 5 s
# (witness.md *The bound*).
#
# Each run with `--repo` first prunes the repo's cache-home `witness.*`
# directories older than 7 days (#1547); the code below says how.
#
# Every call makes its own worktree and setup; witness.md *What a call costs* says why and what
# that costs.
#
# Exit: 0 the mutation was run and reported (red, HOLLOW or unknown — read the
# output); 1 setup failed before it ran, or the mutation could not be taken back out for the
# unmutated rerun; 2 bad arguments; 3 a throwaway worktree could not be
# removed and is still registered; 4 the ledger row was refused; 5 the unmutated suite went
# over the memory cap; 130 interrupted.
set -u
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

usage() { sed -n '/^#   witness-check.sh/,/^#$/p' "${BASH_SOURCE[0]}" | sed '$d; s/^# //' >&2; exit 2; }
die() { echo "witness check: $*" >&2; exit 2; }
kind=witness-mutation
worktree="" id="" file="" old="" new="" patch="" test_cmd="" have_old=0 have_new=0 with_wt=0 worker=0 call_site=0
no_ledger=0 repo_name="" max_slots="" limit="" baseline="" tokens="" memory=4G await=120
ledger_args=()
while [ $# -gt 0 ]; do
  case "$1" in
    --worktree) worktree="${2-}"; shift 2 || usage ;;
    --id) id="${2-}"; shift 2 || usage ;;
    --file) file="${2-}"; shift 2 || usage ;;
    --old) [ $# -ge 2 ] || usage; old="$2"; have_old=1; shift 2 ;;
    --new) [ $# -ge 2 ] || usage; new="$2"; have_new=1; shift 2 ;;
    --patch) patch="${2-}"; shift 2 || usage ;;
    --test) [ $# -ge 2 ] || usage; test_cmd="$2"; shift 2 ;;
    --repo|--ticket|--round|--ledger) [ $# -ge 2 ] || usage; ledger_args+=( "$1" "$2" )
      [ "$1" = --repo ] && repo_name="$2"; shift 2 ;;
    --slots)
      case "${2-}" in ''|*[!0-9]*|0) die "--slots needs a positive integer, got '${2-}'" ;; esac
      max_slots="$2"; shift 2 ;;
    --timeout|--baseline-seconds)
      case "${2-}" in ''|*[!0-9]*|0) die "$1 needs a positive integer, got '${2-}'" ;; esac
      if [ "$1" = --timeout ]; then limit="$2"; else baseline="$2"; fi; shift 2 ;;
    --memory)
      # job-run's own spelling, and never 0: an uncapped mutant is what took WSL down (#2904).
      [[ "${2-}" =~ ^[1-9][0-9]{0,6}[MG]$ ]] || die "--memory needs a cap like 512M or 4G (up to 7 digits), got '${2-}'"
      memory="$2"; shift 2 ;;
    --await-memory)
      # job-run's bounds: 1 to 7200 seconds.
      [[ "${2-}" =~ ^[1-9][0-9]{0,3}$ ]] && [ "$2" -le 7200 ] || die "--await-memory needs 1 to 7200 seconds, got '${2-}'"
      await="$2"; shift 2 ;;
    --no-ledger) no_ledger=1; shift ;;
    --worker) worker=1; shift ;;
    --tokens) [ $# -ge 2 ] || usage; tokens="$2"; shift 2 ;;
    --call-site) call_site=1; shift ;;
    --with-working-tree) with_wt=1; shift ;;
    *) echo "witness check: unknown argument '$1'" >&2; usage ;;
  esac
done
[ -n "$worktree" ] || die "--worktree is required"
[ "$worker" -eq 0 ] || [ "$call_site" -eq 0 ] || die "--worker and --call-site: not both, a row has one type"
[ -z "$tokens" ] || [ "$worker" -eq 1 ] || die "--tokens is for --worker rows only: the other mutations' tokens stay with the reviewer"
[ "$worker" -eq 0 ] || kind=worker-mutation
[ "$call_site" -eq 0 ] || kind=call-site-mutation
[ -n "$id" ] || die "--id is required"
# An id names a directory and an output file, so it is checked before anything exists: a pytest
# nodeid (`tests/a.py::t1[x]`) would put the output file inside its own worktree. Refused by
# name — map the test to a short id and report the mapping — never mangled. A `*` reaches here
# only when the caller's shell left it unexpanded, and is refused the same way.
case "$id" in .|..) die "'$id' is not usable as a mutation id (it names the directory itself)" ;; esac
case "$id" in *[!A-Za-z0-9._-]*) die "'$id' is not usable as a mutation id (letters, digits, . - _)" ;; esac
[ -n "$test_cmd" ] || die "--test is required: the command that runs only the covering suite"
if [ -n "$patch" ]; then
  [ -z "$file" ] && [ "$have_old" -eq 0 ] && [ "$have_new" -eq 0 ] || die "--patch and --file/--old/--new: not both, a call is one mutation"
  [ -f "$patch" ] && [ -r "$patch" ] || die "cannot read patch '$patch'"
  patch=$(realpath "$patch")
else
  [ -n "$file" ] || die "no mutation: give --file <path> --old <string> --new <string> (--new '' deletes), or --patch <file>; --file is missing"
  [ "$have_old" -eq 1 ] || die "--old is missing: give the text to replace"
  [ "$have_new" -eq 1 ] || die "--new is missing: give the replacement (--new '' deletes)"
  [ -n "$old" ] || die "--old is empty: it would occur everywhere, give the text to replace"
  [ "$old" != "$new" ] || die "--old and --new are identical: that mutation changes nothing"
  case "$file" in /*|..|../*|*/..|*/../*) die "--file '$file' is outside the reviewed tree: give a relative path without .." ;; esac
fi
# The per-mutant limit (#1854). 240 s with nothing to scale from, so one hung mutant
# ends well inside the 600 s a foreground Bash call allows (#1921).
[ -z "$limit" ] || [ -z "$baseline" ] || die "--timeout and --baseline-seconds: not both, --timeout would silently win"
if [ -n "$limit" ]; then limit_basis="--timeout"
elif [ -n "$baseline" ]; then
  limit=$(( baseline * 3 )); [ "$limit" -ge 60 ] || limit=60; limit_basis="3x baseline $baseline s, 60 s floor"
else limit=240; limit_basis="no --baseline-seconds given; pass the unmutated run's time to scale it"; fi
# Ledger rows are the review's cost record (#1270): a run that forgot its
# --repo/--ticket would otherwise drop them silently, so skipping them is said.
if [ "$no_ledger" -eq 1 ]; then
  [ "${#ledger_args[@]}" -eq 0 ] || die "--no-ledger with ledger arguments"
else
  case " ${ledger_args[*]-} " in *" --repo "*" --ticket "*|*" --ticket "*" --repo "*) ;;
    *) die "ledger rows need --repo and --ticket (or --no-ledger)" ;;
  esac
fi
top=$(git -C "$worktree" rev-parse --show-toplevel) || exit 1
# The one occurrence is counted in HEAD's copy, the tree every witness is built from, before
# anything is created: a mutation that cannot land is refused, never run and read as a pass.
if [ -z "$patch" ]; then
  if [ "$with_wt" -eq 1 ]; then
    [ -f "$top/$file" ] || die "--file '$file' does not exist in $top"
    occurs=$(python3 "$here/witness_replace.py" count "$old" <"$top/$file"); where="the working tree"
  else
    git -C "$top" cat-file -e "HEAD:$file" 2>/dev/null || die "--file '$file' is not tracked at HEAD in $top"
    occurs=$(git -C "$top" cat-file blob "HEAD:$file" | python3 "$here/witness_replace.py" count "$old"); where=HEAD
  fi
  case "$occurs" in ''|*[!0-9]*) die "could not count --old in '$file'" ;; esac
  [ "$occurs" -eq 1 ] || die "--old occurs $occurs times in '$file' at $where, not once: give enough surrounding text to match exactly one place (nothing was run, no ledger row written)"
fi

# Job control, so the background mutation is its own process group and an interrupt can reach
# the covering suite's whole process tree rather than only the wrapper shell around it.
set -m
# One home (#1324): the review cache's `<repo>` directory, where every other
# file of a review lives, rather than a /tmp directory nothing names. The
# 14-day sweep removes files only; a root kept after exit 3 is pruned by a
# later run once it is 7 days old. `--no-ledger` runs have no repo and keep `mktemp -d`.
if [ -n "$repo_name" ]; then
  # The ledger's own fold of the name (#1527), so `--repo agent-skills` lands in `skills/`.
  home_dir=$(python3 "$here/review_ledger.py" cache-dir --repo "$repo_name") || exit 1
  mkdir -p "$home_dir" || exit 1
  # Prune first (#1547): a killed run is the case the exit sweep misses. A
  # worktree git still lists goes through `git worktree remove`; a directory it
  # does not list (a gitdir already gone) has no registration to leave behind,
  # so `rm` is safe. A failure keeps the directory and says so, and never stops
  # the review. `-mmin +10080` is exactly 7 days; `-mtime +7` would be 8.
  if stale_list=$(find "$home_dir" -mindepth 1 -maxdepth 1 -type d -name 'witness.*' -mmin +10080 2>&1); then
    while IFS= read -r stale; do
      [ -n "$stale" ] || continue
      stale_ok=1
      for w in "$stale"/worktrees/*/; do
        [ -d "$w" ] || continue
        if git -C "$worktree" worktree list --porcelain | grep -qxF "worktree ${w%/}"; then
          git -C "$worktree" worktree remove --force "${w%/}" || stale_ok=0
        else
          rm -rf "$w" || stale_ok=0
        fi
      done
      if [ "$stale_ok" -eq 1 ] && rm -rf "$stale"; then :
      elif [ -d "$stale" ]; then
        echo "witness check: could not prune $stale - kept, remove its worktrees by hand" >&2
      fi
    done <<<"$stale_list"
  else
    echo "witness check: could not list $home_dir for stale witness directories: $stale_list" >&2
  fi
  root=$(mktemp -d "$home_dir/witness.XXXXXX") || exit 1
else
  root=$(mktemp -d) || exit 1
fi
# Checked, not assumed: a TMPDIR (or HOME) under the reviewed tree would put the
# throwaway worktree inside the checkout, and that untracked directory then
# blocks `git worktree remove` and `ship` long after the review reported green.
case "$root" in "$top"/*)
  rmdir "$root"
  echo "witness check: the worktree root is inside the checkout ($root)" >&2; exit 1;;
esac
mkdir -p "$root/worktrees" || exit 1
witness="$root/worktrees/$id"
out="$root/output"
echo "witness check: per-mutant limit $limit s ($limit_basis), memory cap $memory"
# Cleanup that reports rather than covers: an `rm -rf` over a worktree git
# failed to deregister - a full disk is the plausible way - leaves exactly the
# stale entry witness.md says never to create, and the run would exit 0 having
# created it. A failed removal keeps its directory, keeps the root, and says so.
cleanup() {
  cleanup_failed=0
  for w in "$root"/worktrees/*/; do
    [ -d "$w" ] || continue
    git -C "$worktree" worktree remove --force "${w%/}" && continue
    cleanup_failed=$(( cleanup_failed + 1 ))
    echo "witness check: could not remove worktree ${w%/} - it is still registered" >&2
  done
  if [ "$cleanup_failed" -gt 0 ]; then
    echo "witness check: $cleanup_failed worktree(s) left registered; keeping $root - list them with git worktree list and remove them by hand" >&2
    return 1
  fi
  rm -rf "$root" 2>/dev/null
}
# Armed before the first `worktree add`, because a witness check that WORKS makes the covering
# suite fail: that failure is the ordinary outcome. INT and TERM as well: this run is minutes
# long, so a reviewer's ctrl-C is an ordinary way for it to end, and it would otherwise leave a
# registered worktree behind to stall the next `worktree remove` and any later `merge-cleanup`.
# Signalling this shell does not reach its background child, so without this the covering suite
# keeps running after its worktree is force-removed, holding the box and writing into deleted
# paths. Stop it, reap it, and only then clean up.
stop_children() {
  pids=$(jobs -pr)
  [ -n "$pids" ] || return 0
  for pid in $pids; do kill -TERM "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null; done
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    [ -n "$(jobs -pr)" ] || break
    sleep 0.5
  done
  for pid in $(jobs -pr); do kill -KILL "-$pid" 2>/dev/null || kill -KILL "$pid" 2>/dev/null; done
  wait 2>/dev/null
}
trap cleanup EXIT
# The run's last step on every path that gets this far: the worktree goes, the traps with it, and
# `$1`, when given, is the exit status.
close_out() {
  cleanup || exit 3
  trap - EXIT INT TERM
  [ -z "${1-}" ] || exit "$1"
}
trap 'stop_children; cleanup; exit 130' INT TERM
# The bound and its reason are witness.md's *The bound*. What the code adds is the
# refusal to guess: a count that cannot be taken means a full box, not an idle one.
count_failure_said=0
count_slots() { # sets `slots` from the box as it is now
  if ! { room=$(python3 "$here/witness_busy.py" 2>"$root/busy.err") && [[ "$room" =~ ^[0-9]+$ ]]; }; then
    [ "$count_failure_said" -eq 1 ] ||
      echo "witness check: cannot count the working agents, so the box is read as full: $(cat "$root/busy.err")${room:+ the counter answered '$room'}" >&2
    count_failure_said=1
    room=0
  fi
  slots=$(( room / 3 )); [ "$slots" -gt 4 ] && slots=4; [ "$slots" -lt 1 ] && slots=1
  # The worker count a brief states binds this run too (`--slots`), never raises it.
  [ -z "$max_slots" ] || [ "$slots" -le "$max_slots" ] || slots="$max_slots"
}
count_slots
counted=$SECONDS
# A slot is a flock on one of `slots` files, held until this run exits, so calls started side by
# side by one reviewer (or by the three axes) never exceed the bound, and a call over the bound
# waits for a slot instead of declining: a witness check that refuses because the machine is
# loaded is worse than a slow one. The covering command is started without the descriptor, so a
# process it leaves behind never holds a slot.
slot_dir="${HOME:-/tmp}/.cache/agent-reviews/.witness-slots"
command -v flock >/dev/null || { echo "witness check: flock is not installed - cannot bound concurrent calls" >&2; exit 1; }
mkdir -p "$slot_dir" || { echo "witness check: cannot create $slot_dir" >&2; exit 1; }
while :; do
  for n in $(seq 1 "$slots"); do
    exec {slot_fd}>"$slot_dir/slot.$n" || { echo "witness check: cannot open a slot file in $slot_dir" >&2; exit 1; }
    flock -n "$slot_fd"; rc=$?
    [ "$rc" -ne 0 ] || break 2
    # 1 is contention; anything else (no flock, a filesystem that cannot lock) would wait forever.
    [ "$rc" -eq 1 ] || { echo "witness check: flock failed (exit $rc) on $slot_dir/slot.$n - cannot bound concurrent calls" >&2; exit 1; }
    exec {slot_fd}>&-
  done
  sleep 0.2
  # Count again while waiting (#2233): a queue formed on a busy box speeds up when it frees.
  if [ "$(( SECONDS - counted ))" -ge 5 ]; then count_slots; counted=$SECONDS; fi
done
. "$here/witness-setup.sh" || exit 1

# The mutation lands, then the covering command runs, in that order and nowhere else. `reached`
# is set on the line before the command starts: a witness that never got that far (a worktree
# that failed to create, a setup that failed, a patch that did not apply) is `unknown`, whatever
# the exit status of what did run.
reached=0 status="" timed_out=0 cap_end=""
# The covering command, run in the witness under the memory cap (#2904); `$1` names the job-run
# run, `$2` is where its output goes. Sets `status`, `timed_out` and `cap_end`, how the cap ended
# the run (witness-report.sh names its values). CARGO_TARGET_DIR: the worktree isolates the tree,
# not cargo's build, and a shared target dir leaves a mutated build for the next run (#1696).
# `timeout` leaves this job's group, so an interrupt reaches it only through the trap, which
# signals the group; job-run passes the TERM on to it. CLAUDE_CODE_SESSION_ID goes, so the
# job-wake mod never wakes the reviewing session for a mutant it is already waiting on. job-run's
# own limit is a backstop past `timeout`'s, for a suite that ignores the TERM and the KILL both.
# The command goes to bash as a script file, not `-c`: job-run reads a `bash -c` script as an
# agent's own job, refusing one that sleeps in a loop and prepending an ERR trap, and a covering
# suite is neither to judge. The script writes its own output to `$2`, so a suite that prints a
# lot is not slowed by job-run's line-by-line copy, which would count against the time limit.
run_suite() {
  local name="$1" to="$2" started_at record
  printf 'exec >>%q 2>&1\n%s\n' "$to" "$test_cmd" >"$root/covering" || exit 1
  started_at=$(date +%s)
  ( cd "$witness" && exec env -u CLAUDE_CODE_SESSION_ID "$job_run" --name "$name" --memory "$memory" \
      --await-memory "$await" --timeout "$(( limit + 30 ))" -- env DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent \
      CARGO_TARGET_DIR="$witness/target" timeout -k 5 "$limit" bash -o pipefail "$root/covering" \
      </dev/null >"$to" 2>&1 {slot_fd}>&- ) &
  tp=$!
  wait "$tp"; status=$?
  while kill -0 "$tp" 2>/dev/null; do wait "$tp"; status=$?; done
  # 124 (TERM) or 137 (KILL after 5 s) counts as the timeout only when the suite itself ran for
  # the whole limit: the same status earlier is the suite's own.
  timed_out=0
  case "$status" in 124|137) [ "$(( $(date +%s) - started_at ))" -ge "$limit" ] && timed_out=1 ;; esac
  # job-run's exit record: `cause=memory` when the cap killed the run, `cause=refused` when the
  # memory wait ran out, a note when it could not ask systemd what killed it, and no record at all
  # when it refused before starting (its message is then the output). A kill it could not
  # attribute is unknown, never a red: the cap may have been what killed it (defect class 1).
  record="$job_dir/$name/exit"
  cap_end=""
  if [ ! -f "$record" ]; then cap_end=not-started
  elif grep -qx 'cause=refused' "$record"; then cap_end=no-memory
  elif grep -qx 'cause=memory' "$record"; then cap_end=oom
  elif grep -q '^note=.*could not ask systemd whether the memory cap killed it' "$record"; then cap_end=unattributed
  fi
  rm -rf "${job_dir:?}/$name"
}
job_run="$here/../flow/bin/job-run"
job_dir="${HOME:?}/.cache/agent-jobs"
started=$(date +%s)
if git -C "$worktree" worktree add --detach -q "$witness" HEAD && prepare "$witness"; then
  applied=0
  if [ "$with_wt" -eq 1 ] && ! carry_working_tree; then
    echo "witness check: could not carry the reviewed tree's uncommitted state into the witness" >"$out"
  elif [ -n "$patch" ]; then
    if git -C "$witness" apply "$patch" >"$out" 2>&1; then applied=1
    else echo "witness check: the patch does not apply at HEAD" >>"$out"; fi
  else
    # The unmutated file is kept for the rerun a cap kill needs.
    cp "$witness/$file" "$root/unmutated" &&
      python3 "$here/witness_replace.py" apply "$witness/$file" "$old" "$new" >"$out" 2>&1 && applied=1
  fi
  if [ "$applied" -eq 1 ]; then
    reached=1
    : >"$out"
    run_suite "witness-$$-$id" "$out"
    if [ "$cap_end" = oom ]; then
      # A cap kill is the tests noticing only if the unmutated suite fits under the same cap. The
      # file goes back with a fresh mtime, never `cp -p`: a build that compares times (make,
      # cargo's shared target) would otherwise reuse the mutant's build for the rerun.
      mutant_status=$status
      if [ -n "$patch" ]; then git -C "$witness" apply -R "$patch"; else cp "$root/unmutated" "$witness/$file"; fi ||
        { echo "witness check: could not take the mutation back out to rerun the suite unmutated" >&2; exit 1; }
      echo "witness check: $id went over the $memory memory cap; rerunning the suite unmutated under the same cap"
      run_suite "witness-$$-$id-unmutated" "$root/unmutated-output"
      case "$cap_end" in
        oom)
          echo "witness check: the unmutated suite also goes over the $memory memory cap, so a cap kill says nothing about $id - pass a larger --memory and run it again (no ledger row written)" >&2
          close_out 5 ;;
        no-memory|not-started|unattributed)
          echo "witness check: $id was killed at the $memory memory cap, but the unmutated rerun did not finish under it, so whether the tests noticed is unknown; the rerun's output follows" >>"$out"
          cat "$root/unmutated-output" >>"$out" ;;
        *) cap_end=oom status=$mutant_status timed_out=0 ;;
      esac
    fi
  fi
fi
seconds=$(( $(date +%s) - started ))

. "$here/witness-report.sh" || exit 1
{ outcome=$(witness_outcome "$id" "$out" "$reached" "$status" "$timed_out" "$limit" "$nm_missing" "$cap_end" "$memory" 3>&4); } 4>&1 || exit 1
# One ledger row (#1270), before cleanup removes its files.
append_ok=1
if [ "$no_ledger" -eq 0 ]; then
  printf '%s\n' "$outcome" >"$root/outcome"
  target_args=()
  if [ -z "$patch" ]; then
    target_args=( --mutated-file "$file" --old-sha256 "$(printf '%s' "$old" | sha256sum | cut -d' ' -f1)" )
  fi
  [ -z "$tokens" ] || target_args+=( --tokens "$tokens" )
  [ ! -f "$out" ] || target_args+=( --output-file "$out" )
  python3 "$here/review_ledger.py" append "${ledger_args[@]}" --type "$kind" \
    --mutation-id "$id" --status-file "$root/outcome" --seconds "$seconds" \
    "${target_args[@]}" || append_ok=0
fi
close_out
[ "$append_ok" -eq 1 ] || { echo "witness check: the mutation row was not appended - put the refusal above on the first line of your summary" >&2; exit 4; }
exit 0
