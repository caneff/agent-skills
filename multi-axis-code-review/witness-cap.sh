# shellcheck shell=bash
# Sourced by witness-check.sh: the memory cap. Reads `test_cmd`, `root`, `witness`,
# `limit`, `memory`, `await`, `slot_fd`, `id`, `file`, `patch` and `out`; defines `run_mutant`,
# which sets `status`, `timed_out` and `cap_end` for `witness_outcome`.
#
# A mutant the cap kills is rerun unmutated under the same cap: under it, the mutant reads
# `red (oom)`; over it too, the cap says nothing about the mutant, so the check exits 5 and
# writes no row. A `red (oom)` row is `red` with `oom: true`. A suite job-run's admission will not
# fit waits up to `--await-memory` seconds (120 unless given), then reads `unknown (no memory)`;
# a job-run refusal for another reason, or a kill it cannot attribute to the cap, reads `unknown`.
# The suite gets no user-bus address, so a browser it starts stays inside the cap.

# The covering command, run in the witness under the memory cap; `$1` names the job-run run,
# `$2` is where its output goes. Sets `status`, `timed_out` and `cap_end`.
# - CARGO_TARGET_DIR: a shared target dir leaves a mutated build for the next run.
# - `timeout` leaves this job's group, so an interrupt reaches it only through the trap.
# - CLAUDE_CODE_SESSION_ID unset: job-wake must not wake the reviewing session for a mutant.
# - job-run's own limit is a backstop for a suite that ignores the TERM and the KILL.
# - A script file, not `bash -c`: job-run judges a `-c` script as an agent's own job.
# - The script writes its own output: job-run's line-by-line copy would count against the limit.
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
  # memory wait ran out, `unattributed=1` when it could not ask systemd, and no record when it
  # refused before starting. A kill it could not attribute is unknown, never red: the cap may have killed it.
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
