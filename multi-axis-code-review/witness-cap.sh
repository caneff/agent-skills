# shellcheck shell=bash
# Sourced by witness-check.sh: the memory cap (#2904). Reads `test_cmd`, `root`, `witness`,
# `limit`, `memory`, `await`, `slot_fd`, `id`, `file`, `patch` and `out`; defines `run_mutant`,
# which sets `status`, `timed_out` and `cap_end` for `witness_outcome`.
#
# The covering suite runs under `flow/bin/job-run --memory`, 4G unless `--memory
# <n>M|<n>G` (up to 7 digits, job-run's limit) says otherwise, with no user-bus address so a
# browser it starts stays inside the cap (#2896). A mutant the cap kills is rerun unmutated
# under the same cap: if that run stays under it, the mutant reads `red (oom)` and its ledger
# row is `red` with `oom: true`; if the unmutated suite goes over too, the cap says nothing about
# the mutant, so the check stops with exit 5, naming the cap, and writes no row. A suite that
# job-run's admission will not fit waits for memory up to `--await-memory` seconds (120 unless
# given), then reads `unknown (no memory)`; one job-run refuses for another reason (no cap can be
# applied), or whose kill job-run could not attribute to the cap, reads `unknown`.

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
  # The suite's first line records its own start, so a wait for memory before it began, or the
  # sweep after job-run's launch, is not counted as the suite's time.
  rm -f "$root/started"
  printf 'date +%%s >%q\nexec >>%q 2>&1\n%s\n' "$root/started" "$to" "$test_cmd" >"$root/covering" || exit 1
  ( cd "$witness" && exec env -u CLAUDE_CODE_SESSION_ID JOB_RUN_LOAD_LIMIT=0 "$job_run" --name "$name" --memory "$memory" \
      --await-memory "$await" --timeout "$(( limit + 30 ))" -- env DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent \
      CARGO_TARGET_DIR="$witness/target" timeout -k 5 "$limit" bash -o pipefail "$root/covering" \
      </dev/null >"$to" 2>&1 {slot_fd}>&- ) &
  tp=$!
  wait "$tp"; status=$?
  while kill -0 "$tp" 2>/dev/null; do wait "$tp"; status=$?; done
  # 124 (TERM) or 137 (KILL after 5 s) counts as the timeout only when the suite itself ran for
  # the whole limit: the same status earlier is the suite's own. A suite that never wrote its
  # start did not run, so its status is not a timeout.
  timed_out=0
  started_at=$(cat "$root/started" 2>/dev/null)
  case "$status" in 124|137) [[ "$started_at" =~ ^[0-9]+$ ]] && [ "$(( $(date +%s) - started_at ))" -ge "$limit" ] && timed_out=1 ;; esac
  # job-run's exit record: `cause=memory` when the cap killed the run, `cause=refused` when the
  # memory wait ran out, `unattributed=1` when it could not ask systemd what killed it, and no
  # record at all
  # when it refused before starting (its message is then the output). A kill it could not
  # attribute is unknown, never a red: the cap may have been what killed it (defect class 1).
  record="$job_dir/$name/exit"
  cap_end=""
  if [ ! -f "$record" ]; then cap_end=not-started
  elif grep -qx 'cause=refused' "$record"; then cap_end=no-memory
  elif grep -qx 'cause=memory' "$record"; then cap_end=oom
  elif grep -qx 'unattributed=1' "$record"; then cap_end=unattributed
  fi
  rm -rf "${job_dir:?}/$name"
}
job_run="$here/../flow/bin/job-run"
job_dir="${HOME:?}/.cache/agent-jobs"

# The covering command on the mutant. A cap kill is the tests noticing only if the unmutated
# suite fits under the same cap, so one is rerun unmutated: exit 5 when that goes over too.
run_mutant() {
  local mutant_status
  run_suite "witness-$$-$id" "$out"
  [ "$cap_end" = oom ] || return 0
  # The file goes back with a fresh mtime, never `cp -p`: a build that compares times (make,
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
}
