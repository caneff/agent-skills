#!/usr/bin/env bash
# Contract test for cron-check.sh: a fake `crontab` on PATH and a fixture HOME
# whose job records the real job-run writes, so nothing reads the live crontab
# or ~/.cache/agent-jobs. Run: bash flow/cron-check.test.sh
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
check="$here/cron-check.sh"
jobrun="$here/bin/job-run"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"; [ -z "${wrapper:-}" ] || kill "$wrapper" 2>/dev/null' EXIT
fails=0

fixture() { # fixture <name> -> sets HOME_DIR, TAB, BIN
  HOME_DIR="$tmp/$1/home"; TAB="$tmp/$1/crontab"; BIN="$tmp/$1/bin"
  mkdir -p "$HOME_DIR" "$BIN"; : > "$TAB"
  printf '#!/usr/bin/env bash\n[ "$1" = -l ] || exit 2\ncat "%s"\n' "$TAB" > "$BIN/crontab"
  chmod +x "$BIN/crontab"
}
tab() { printf '%s\n' "$@" >> "$TAB"; }
line() { echo "* * * * * job-run --name cron-$1 -- x  # job:$1 every:$2"; }
# Free memory is fixed, so a launch here is never refused on a loaded box.
printf 'MemAvailable:   %s kB\n' $((64 * 1024 * 1024)) > "$tmp/meminfo"
ran() { # ran <tag> <exit code>: one real job-run record
  HOME="$HOME_DIR" JOB_RUN_MEMINFO="$tmp/meminfo" bash "$jobrun" --memory 4G --name "cron-$1" -- sh -c "exit $2" >/dev/null 2>&1
}
record() { echo "$HOME_DIR/.cache/agent-jobs/cron-$1"; }
aged() { sed -i 's/^ended=.*/ended=2020-01-01T00:00:00Z/' "$(record "$1")/exit"; }
run() { out=$(HOME="$HOME_DIR" PATH="$BIN:$PATH" bash "$check" "$@" 2>&1); rc=$?; }
# says <name> <regex per expected output line>...: exactly those lines, exit 0
says() {
  local name=$1 n=0 re; shift
  if [ "$rc" != 0 ]; then echo "FAIL: $name: exit $rc: $out"; fails=1; return; fi
  [ -n "$out" ] && n=$(printf '%s\n' "$out" | wc -l)
  if [ "$n" != $# ]; then echo "FAIL: $name: want $# line(s), got $n: $out"; fails=1; return; fi
  for re in "$@"; do
    printf '%s\n' "$out" | grep -Eq -- "$re" || { echo "FAIL: $name: no line matches '$re': $out"; fails=1; return; }
  done
  echo "PASS: $name"
}
stamp='20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9:]{8}Z'

fixture failed; tab "$(line boom 1d)"; ran boom 7; run
says "a non-zero exit names tag, code and end time" "^cron job boom: exit 7 at $stamp\$"
ran boom 0; run
says "one clean run clears the notice"

fixture unrecorded; tab "$(line never 1d)"; run
says "a tagged job with no record prints a line" '^cron job never: no job-run record \(never run, record pruned after 14 days, or not wrapped'

fixture stale; tab "$(line old 1d)"; ran old 0; aged old; run
says "a clean run older than twice every: prints a line" '^cron job old: no run since 2020-01-01T00:00:00Z \(every:1d\)$'

fixture garbled; tab "$(line bad 1d)"; ran bad 0; sed -i 's/^ended=.*/ended=not-a-date/' "$(record bad)/exit"; run
says "an unreadable end time prints a line" '^cron job bad: unreadable job-run record: finished cron-bad rc=0'

fixture units; tab "$(line m 5m)" "$(line h 2h)" "$(line w 1w)"
for t in m:9:11 h:3:5 w:13:15; do
  IFS=: read -r tag inside outside <<< "$t"
  unit=minutes; [ "$tag" = h ] && unit=hours; [ "$tag" = w ] && unit=days
  ran "$tag" 0
  sed -i "s/^ended=.*/ended=$(date -u -d "$inside $unit ago" +%FT%TZ)/" "$(record "$tag")/exit"
done
run; says "a run inside twice every: is healthy, in m, h and w"
for t in m:11:minutes h:5:hours w:15:days; do
  IFS=: read -r tag n unit <<< "$t"
  sed -i "s/^ended=.*/ended=$(date -u -d "$n $unit ago" +%FT%TZ)/" "$(record "$tag")/exit"
done
run; says "a run past twice every: is stale, in m, h and w" '^cron job m: no run' '^cron job h: no run' '^cron job w: no run'

fixture killed; tab "$(line gone 1d)"; ran gone 0; rm "$(record gone)/exit"; echo 999999999 > "$(record gone)/pid"; run
says "a run with no exit record is killed" '^cron job gone: killed \(no exit record\)'

# A live run's pid is a process whose command line names job-run, as the wrapper's does.
(exec -a job-run sleep 600) & wrapper=$!
fixture running; tab "$(line busy 1h)"; ran busy 0; rm "$(record busy)/exit"; echo "$wrapper" > "$(record busy)/pid"; run
says "a live run is healthy"
touch -d '3 hours ago' "$(record busy)/pid"; run
says "a live run older than twice every: prints a line" '^cron job busy: still running'

fixture healthy; tab "$(line a 1d)" "$(line b 1m)"; ran a 0; ran b 0; run
says "a healthy crontab prints nothing"

fixture untagged; tab '* * * * * bash beat.sh' '0 8 * * 1 node scan.mjs  # career-ops-scan' \
  "# $(line off 1d)" 'PATH=/usr/bin' ''; run
says "untagged, commented-out and env lines are ignored"

fixture malformed; tab "$(line typo 1x)" "$(line zero 0d)" '* * * * * x  # job:bare' \
  '* * * * * x  # job:a/b every:1d'; run
says "a malformed tag comment prints a line naming it" \
  '^cron job typo: malformed every: .*every:1x' '^cron job zero: malformed every: .*every:0d' \
  '^cron job bare: malformed every: ' '^cron job a/b: cannot read its job-run status'

fixture nocrontab
printf '#!/usr/bin/env bash\necho "no crontab for u" >&2; exit 1\n' > "$BIN/crontab"; run
says "no crontab at all is no jobs"
printf '#!/usr/bin/env bash\necho "cannot open spool" >&2; exit 1\n' > "$BIN/crontab"; run
says "a crontab that cannot be read prints a line" '^cron check: crontab -l failed: cannot open spool$'

fixture hook; tab "$(line boom 1d)"; ran boom 3; run --hook
if [ "$rc" = 0 ] && jq -e '(.systemMessage | test("^cron job boom: exit 3 at "))
    and (keys == ["systemMessage"])' <<<"$out" >/dev/null 2>&1
then echo "PASS: --hook shows the lines to the user only"
else echo "FAIL: --hook output: rc=$rc $out"; fails=1; fi
printf '#!/bin/sh\nexit 1\n' > "$BIN/jq"; chmod +x "$BIN/jq"; run --hook
says "--hook falls back to plain lines when jq fails" '^cron job boom: exit 3 at '
rm "$BIN/jq"
ran boom 0; run --hook
says "--hook prints nothing when healthy"

if jq -e '[.hooks.SessionStart[].hooks[].command] | any(test("/flow/cron-check\\.sh --hook$"))' \
  "$here/claude/settings.json" >/dev/null 2>&1
then echo "PASS: SessionStart runs cron-check.sh --hook"
else echo "FAIL: no SessionStart hook runs cron-check.sh --hook"; fails=1; fi

exit "$fails"
