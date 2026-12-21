#!/usr/bin/env bash
# Contract test for job-run --list, and for the exit record's shape: written whole (#3087, #3098).
# Run: bash flow/bin/job-run-list.test.sh
set -uo pipefail
# shellcheck source=flow/bin/job-run-testlib.sh
source "$(dirname "${BASH_SOURCE[0]}")/job-run-testlib.sh" || exit 1

# --list: one line per run, newest start first, always exit 0 (#3087).
rm -rf "$jobs_dir"; mkdir -p "$jobs_dir"
"$job_run" --name ls-old --agent agent-7 -- sh -c 'exit 3' >/dev/null 2>&1
touch -d '2020-01-01T00:00:00Z' "$jobs_dir/ls-old/pid"
CLAUDE_CODE_SESSION_ID=sess-A "$job_run" --name ls-mine -- true >/dev/null 2>&1
CLAUDE_CODE_SESSION_ID=sess-B "$job_run" --name ls-other -- true >/dev/null 2>&1
mkdir -p "$jobs_dir/ls-dead"; echo 999999 > "$jobs_dir/ls-dead/pid"
touch -d '2021-01-01T00:00:00Z' "$jobs_dir/ls-dead/pid"
"$job_run" --name ls-live -- sh -c 'echo started; sleep 30' >/dev/null 2>&1 &
live=$!
await_started ls-live
out=$("$job_run" --list 2>&1); rc=$?
[ "$rc" = 0 ] && ok "--list exits 0" || no "--list exits 0" "rc=$rc"
[ "$(wc -l <<<"$out")" = 5 ] && ok "--list prints one line per run" || no "--list prints one line per run" "$out"
[ "$(awk 'NR>3{print $1}' <<<"$out" | tr '\n' ' ')" = "ls-dead ls-old " ] \
  && ok "--list puts the newest start first" || no "--list puts the newest start first" "$out"
grep -q '^ls-live alive 20[0-9-]*T[0-9:]*Z launcher=-$' <<<"$out" && ok "--list names a live run alive" || no "--list names a live run alive" "$out"
grep -q '^ls-old rc=3 2020-01-01T00:00:00Z launcher=agent-7$' <<<"$out" && ok "--list gives the exit code, start time and launcher" || no "--list gives the exit code, start time and launcher" "$out"
grep -q '^ls-dead killed 2021-01-01T00:00:00Z' <<<"$out" && ok "--list names a run with no exit record killed" || no "--list names a run with no exit record killed" "$out"
out=$(CLAUDE_CODE_SESSION_ID=sess-A "$job_run" --list --session 2>&1); rc=$?
[ "$rc" = 0 ] && [ "$(awk '{print $1}' <<<"$out")" = ls-mine ] \
  && ok "--list --session keeps this session's runs" || no "--list --session keeps this session's runs" "rc=$rc $out"
out=$(env -u CLAUDE_CODE_SESSION_ID "$job_run" --list --session 2>&1); rc=$?
[ "$rc" = 0 ] && [ "$(wc -l <<<"$out")" = 1 ] && [[ "$out" == *CLAUDE_CODE_SESSION_ID* ]] \
  && ok "--list --session with no session id lists nothing and says why" || no "--list --session with no session id lists nothing and says why" "rc=$rc $out"
for extra in "--name x" "--status ls-old" "--wait ls-old" "--stop ls-old" "--check --" "--can-cap" "--memory-status"; do
  # shellcheck disable=SC2086
  out=$("$job_run" --list $extra 2>&1); rc=$?
  [ "$rc" = 1 ] && [[ "$out" == *"--list takes only --session"* ]] \
    && ok "--list $extra is refused" || no "--list $extra is refused" "rc=$rc out=$out"
done
out=$("$job_run" --session 2>&1); rc=$?
[ "$rc" = 1 ] && [[ "$out" == *"--session applies to --list only"* ]] && ok "--session alone is refused" || no "--session alone is refused" "rc=$rc"
kill "$live" 2>/dev/null; wait "$live" 2>/dev/null

# The exit record lands whole: a shim `mv` sees it renamed from exit.new onto exit, which an
# in-place write never does (#3098).
mkdir -p "$tmp/mvbin"
printf '#!/bin/bash\ncase "$1" in */exit.new) [ -e "$1" ] && [ "${2##*/}" = exit ] && echo "$1" >> "%s/renames" ;; esac\nexec %s "$@"\n' "$tmp" "$(type -P mv)" > "$tmp/mvbin/mv"
chmod +x "$tmp/mvbin/mv"
PATH="$tmp/mvbin:$PATH" "$job_run" --name atomic -- sh -c 'exit 4' >/dev/null 2>&1
PATH="$tmp/mvbin:$PATH" "$job_run" --name atomic-wait --await-memory 1 --memory 400M -- true >/dev/null 2>&1
grep -qx "$jobs_dir/atomic/exit.new" "$tmp/renames" 2>/dev/null \
  && ok "a finished run's exit record is renamed into place from exit.new" \
  || no "a finished run's exit record is renamed into place from exit.new" "$(cat "$tmp/renames" 2>&1)"
[ ! -e "$jobs_dir/atomic/exit.new" ] && grep -q '^rc=4$' "$jobs_dir/atomic/exit" \
  && ok "a finished run leaves exit and no exit.new" || no "a finished run leaves exit and no exit.new" "$(ls "$jobs_dir/atomic")"

# A failed run whose kill systemd could not attribute carries a structured field, so a caller
# never greps the note's prose (#3098); a run that exits 0, or whose cause is known, does not.
mkdir -p "$tmp/nosystemctl"
printf '#!/bin/sh\nexit 1\n' > "$tmp/nosystemctl/systemctl"; chmod +x "$tmp/nosystemctl/systemctl"
PATH="$tmp/nosystemctl:$PATH" "$job_run" --name unat-fail -- false >/dev/null 2>&1
PATH="$tmp/nosystemctl:$PATH" "$job_run" --name unat-ok -- true >/dev/null 2>&1
"$job_run" --name unat-asked -- false >/dev/null 2>&1
grep -qx 'unattributed=1' "$jobs_dir/unat-fail/exit" && ! grep -q unattributed "$jobs_dir/unat-ok/exit" "$jobs_dir/unat-asked/exit" \
  && ok "the exit record carries unattributed=1 only for a failed run systemd could not explain" \
  || no "the exit record carries unattributed=1 only for a failed run systemd could not explain" "$(cat "$jobs_dir"/unat-*/exit)"
[[ "$("$job_run" --status unat-fail)" == finished*"rc=1 cause=exit"*"could not ask systemd"* ]] \
  && ok "--status still reads the record with the field in it" || no "--status still reads the record with the field in it" "$("$job_run" --status unat-fail)"

[ "$fails" = 0 ] && echo "ALL PASS"
exit "$fails"
