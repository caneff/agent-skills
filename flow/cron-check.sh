#!/usr/bin/env bash
# Print one line per failed unattended cron job (#1424), for a SessionStart
# hook. `crontab -l` is the only list of jobs. A job is a line ending in
#   # job:<tag> every:<n><m|h|d|w>
# that runs its command through `job-run --name cron-<tag> --memory 4G -- <cmd>`,
# whose record is what is read here. A launch job-run refuses for memory leaves
# the previous clean record in place, so it shows only once that record is older
# than twice the job's `every:`. A line with no `# job:` comment is not a job.
# A job fails on a non-zero exit, a kill (no exit record), no record at all, or
# nothing newer than twice its `every:` (cron itself not running). The next
# clean run clears its line. Prints nothing when all is healthy and always
# exits 0: the lines are the report.
# job-run drops a record 14 days old, so an `every:` of 7d or more can read as
# "no job-run record" instead of "no run since".
# --hook prints the lines as SessionStart hook JSON with `systemMessage`, which
# the user sees and the model does not: a cron failure is not a session's task.
# Usage: cron-check.sh [--hook]
set -uo pipefail
jobrun="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/bin/job-run"
hook=""
case "${1-}" in
  "") ;;
  --hook) hook=1 ;;
  *) echo "usage: cron-check.sh [--hook]" >&2; exit 2 ;;
esac

# check <tag> <n> <unit>: prints the job's line, or nothing when it is healthy
check() {
  local tag=$1 n=$2 unit=$3 name="cron-$1" secs out rc at when
  case "$unit" in m) secs=60 ;; h) secs=3600 ;; d) secs=86400 ;; w) secs=604800 ;; esac
  out=$(bash "$jobrun" --status "$name" 2>&1); rc=$?
  case "$rc" in
    0)
      local code ended
      code=$(sed -n 's/.* rc=\([0-9]*\) .*/\1/p' <<<"$out")
      ended=$(sed -n 's/.* ended=\([^ ]*\).*/\1/p' <<<"$out")
      [ "$code" = 0 ] || { echo "cron job $tag: exit ${code:-unknown} at ${ended:-unknown}"; return; }
      at=$(date -d "${ended:-unreadable}" +%s 2>/dev/null) ||
        { echo "cron job $tag: unreadable job-run record: $out"; return; }
      when="no run since $ended" ;;
    10)
      # A run holds its name, so cron's later runs are skipped while it lives.
      # "starting" (no pid yet) has no start time and is healthy.
      [[ $out == starting* ]] && return
      local started
      started=$(sed -n 's/.* started=\([^ ]*\).*/\1/p' <<<"$out")
      at=$(date -d "${started:-unreadable}" +%s 2>/dev/null) ||
        { echo "cron job $tag: unreadable job-run record: $out"; return; }
      when="still running since $started" ;;
    11) echo "cron job $tag: killed (no exit record); see job-run --status $name"; return ;;
    12) echo "cron job $tag: no job-run record (never run, record pruned after 14 days, or not wrapped in job-run --name $name)"; return ;;
    *) echo "cron job $tag: cannot read its job-run status: $out"; return ;;
  esac
  [ $(($(date +%s) - at)) -le $((2 * 10#$n * secs)) ] || echo "cron job $tag: $when (every:$n$unit)"
}

report() {
  local table err line
  err=$(mktemp) || { echo "cron check: mktemp failed"; return; }
  if ! table=$(crontab -l 2>"$err"); then
    grep -q '^no crontab for ' "$err" || echo "cron check: crontab -l failed: $(tr '\n' ' ' <"$err" | sed 's/ $//')"
    rm -f "$err"; return
  fi
  rm -f "$err"
  while IFS= read -r line; do
    [[ $line =~ ^[[:space:]]*# ]] && continue
    [[ $line =~ \#[[:space:]]*job:([^[:space:]]*)(.*)$ ]] || continue
    local tag=${BASH_REMATCH[1]} rest=${BASH_REMATCH[2]}
    if [[ $rest =~ ^[[:space:]]+every:0*([1-9][0-9]*)([mhdw])[[:space:]]*$ ]]; then
      check "$tag" "${BASH_REMATCH[1]}" "${BASH_REMATCH[2]}"
    else
      echo "cron job $tag: malformed every: in its tag comment (want every:<n><m|h|d|w>): # job:$tag$rest"
    fi
  done <<<"$table"
}

lines=$(report)
[ -n "$lines" ] || exit 0
# A failing jq falls back to the plain lines, never to silence.
[ -n "$hook" ] && jq -nc --arg m "$lines" '{systemMessage: $m}' 2>/dev/null && exit 0
printf '%s\n' "$lines"
