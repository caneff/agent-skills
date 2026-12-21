#!/usr/bin/env bash
# Guards the witness check's verdict: a mutation that never reached its covering command, or
# hung past its limit, is never read as a pass or a plain red (#1854, #2325).
set -euo pipefail
# shellcheck source=witness-check-testlib.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/witness-check-testlib.sh"

# --- class 1: a mutation that never reached its covering command is `unknown`, never a pass ---
out="$(run "$repo" --id sil1 "${break_m1[@]}" --test 'exit 4' --no-ledger)" || true
check "a covering command that failed silently was not reported unknown" \
  bash -c 'grep -q "^sil1: unknown" <<<"$1" && ! grep -q "^sil1: red" <<<"$1"' _ "$out"
out="$(run "$repo" --id ne1 "${break_m1[@]}" --test '/nonexistent/covering-suite' --no-ledger)" || true
check "a covering command that never executed was not reported unknown" \
  bash -c 'grep -q "^ne1: unknown" <<<"$1" && ! grep -q "^ne1: red" <<<"$1"' _ "$out"
# A `git worktree add` that fails (a shim refusing exactly this path) is unknown, with a row.
mkdir -p "$scratch/bin-git"
cat >"$scratch/bin-git/git" <<SHIM
#!/usr/bin/env bash
adding=0
for a in "\$@"; do [ "\$a" = add ] && adding=1; done
if [ "\$adding" = 1 ]; then
  for a in "\$@"; do case "\$a" in */bad) echo "fatal: shim refuses \$a" >&2; exit 128;; esac; done
fi
exec "$real_git" "\$@"
SHIM
chmod +x "$scratch/bin-git/git"; cp "$scratch/bin/ps" "$scratch/bin-git/ps"
uw="$scratch/unknown-wt.jsonl"
out="$(shim="$scratch/bin-git" run "$repo" --id bad "${break_m1[@]}" --test 'echo RAN; exit 1' --repo skills --ticket 3 --ledger "$uw")" || true
check "a mutation whose worktree could not be created was not reported unknown" grep -q '^bad: unknown' <<<"$out"
check "its covering command ran anyway" bash -c '! grep -q RAN <<<"$1"' _ "$out"
check "its ledger row is not unknown" [ "$(row_field "$uw" bad outcome)" = unknown ]
check "the failed-worktree run left worktrees registered" [ "$(trees)" -eq 2 ]

# --- pipes and signals: the covering command's own exit status is the outcome ---
out="$(run "$repo" --id pp1 "${break_m1[@]}" --test 'false | tail -1; echo done-after-pipe; false | tail -1' --no-ledger)" || true
check "a failing test piped through tail read as a pass (pipe status, not the test's)" grep -q '^pp1: red' <<<"$out"
out="$(run "$repo" --id sp1 "${break_m1[@]}" --test 'echo x; kill -PIPE $$' --no-ledger)" || true
check "a SIGPIPE status was not reported unknown" grep -q '^sp1: unknown' <<<"$out"

# #2325: a Python module that failed to load is unknown, not a red: the assertion never ran.
t="$(make_repo pyimport 'printf "from json import loads\nassert loads(\"1\") == 1\n" >imp.py')"
il="$scratch/import.jsonl"
out="$(run "$t" --id im1 --file imp.py --old 'from json' --new 'from json_gone' --repo skills --ticket 1 --ledger "$il" --test 'python3 imp.py')" || true
check "a mutated import (ModuleNotFoundError) was not reported unknown" \
  bash -c 'grep -q "^im1: unknown .*failed to load" <<<"$1" && ! grep -q "^im1: red" <<<"$1"' _ "$out"
check "the load failure's ledger row is not unknown" [ "$(row_field "$il" im1 outcome)" = unknown ]
out="$(run "$t" --id im2 --file imp.py --old 'import loads' --new 'import gone as loads' --no-ledger --test 'python3 imp.py')" || true
check "a mutated import (ImportError) was not reported unknown" grep -q '^im2: unknown .*failed to load' <<<"$out"
# pytest prints the exception on an `E   ` line.
out="$(run "$t" --id im3 --file imp.py --old 'from json' --new 'from json_gone' --no-ledger --test 'echo "E   ModuleNotFoundError: No module named x"; exit 1')" || true
check "pytest's E line for a load failure was not reported unknown" grep -q '^im3: unknown .*failed to load' <<<"$out"
# A bare `raise ImportError` prints no colon.
out="$(run "$t" --id im5 --file imp.py --old '== 1' --new '== 2' --no-ledger --test 'echo "ImportError"; exit 1')" || true
check "a bare ImportError line was not reported unknown" grep -q '^im5: unknown .*failed to load' <<<"$out"
# A line that only names the error, or a longer name that starts with it, is still a red.
out="$(run "$t" --id im4 --file imp.py --old '== 1' --new '== 2' --no-ledger --test 'echo "handler swallowed ImportError: x"; exit 1')" || true
check "a message that mentions ImportError was not red" grep -q '^im4: red' <<<"$out"
out="$(run "$t" --id im6 --file imp.py --old '== 1' --new '== 2' --no-ledger --test 'echo "ImportErrorHandler failed"; exit 1')" || true
check "a name that only starts with ImportError was not red" grep -q '^im6: red' <<<"$out"
# An assertion that fired wins over a load failure printed beside it (a child's traceback).
n=0
for line in 'FAIL: the constraint under test' 'AssertionError' 'E       assert 1 == 2' 'E   AssertionError: x'; do
  n=$((n + 1))
  out="$(run "$t" --id "as$n" --file imp.py --old '== 1' --new '== 2' --no-ledger \
    --test "printf '%s\n' 'ModuleNotFoundError: No module named x' '$line'; exit 1")" || true
  check "an assertion line '$line' beside a load failure was not red" grep -q "^as$n: red" <<<"$out"
done

# --- #1854: a mutant that hangs ends at its limit, reads `red (timeout)`, and leaves no child ---
tl="$scratch/timeout.jsonl"
hang="echo 'MUTANT-h1: hanging'; sh -c 'echo \$\$ >$scratch/h1.gpid; exec sleep 30' & wait"
t_start=$(date +%s)
out="$(run "$repo" --id h1 "${break_m1[@]}" --test "$hang" --timeout 2 --repo skills --ticket 4 --ledger "$tl")" ||
  { echo "FAIL: the timeout run exited non-zero" >&2; echo "$out" >&2; fail=1; }
check "a 2 s limit let the hanging mutant run $(( $(date +%s) - t_start )) s" [ $(( $(date +%s) - t_start )) -lt 15 ]
check "the hanging mutant was not reported 'red (timeout)'" grep -q '^h1: red (timeout)' <<<"$out"
check "the hanging mutant's ledger row is '$(row_field "$tl" h1 outcome timeout)', wanted 'red True'" [ "$(row_field "$tl" h1 outcome timeout)" = "red True" ]
gp="$(cat "$scratch/h1.gpid" 2>/dev/null || true)"
if [ -z "$gp" ]; then echo "FAIL: the hanging mutant's grandchild never started" >&2; fail=1
elif kill -0 "$gp" 2>/dev/null; then echo "FAIL: the hanging mutant's grandchild $gp outlived the run" >&2; kill -KILL "$gp" 2>/dev/null || true; fail=1; fi
# C1: a suite's own exit 124 well under the limit is its own red, never a timeout.
out="$(run "$repo" --id h3 "${break_m1[@]}" --test 'echo "MUTANT-h3: own 124"; exit 124' --timeout 30 --repo skills --ticket 4 --ledger "$tl")" || true
check "a mutant exiting 124 under the limit was labelled a timeout" bash -c '! grep -q "red (timeout)" <<<"$1" && grep -q "^h3: red" <<<"$1"' _ "$out"
check "h3's ledger row is not a plain red" [ "$(row_field "$tl" h3 outcome)" = red ]
# A wait for memory before the suite starts is not the suite's time: 4 s of waiting then the
# suite's own exit 124 at once, under a 3 s limit, is the suite's own red, not a timeout (#3098).
printf 'MemAvailable: 1000 kB\n' >"$scratch/meminfo-wait"
( sleep 4; printf 'MemAvailable: %s kB\n' $((64 * 1024 * 1024)) >"$scratch/meminfo-wait.new"; mv "$scratch/meminfo-wait.new" "$scratch/meminfo-wait" ) &
flip=$!
out="$(JOB_RUN_MEMINFO="$scratch/meminfo-wait" JOB_RUN_AWAIT_INTERVAL=1 run "$repo" --id wt1 "${break_m1[@]}" --test 'echo "MUTANT-wt1: own 124"; exit 124' --timeout 3 --await-memory 30 --memory 64M --no-ledger)" || true
wait "$flip"
check "a 4 s memory wait made the suite's own 124 read as a timeout: $out" \
  bash -c '! grep -q "red (timeout)" <<<"$1" && grep -q "^wt1: red" <<<"$1"' _ "$out"
# A baseline sets the limit at 3x with a 60 s floor; with neither flag it is 240 s, and says so.
limit_of() { run "$repo" --id lim1 "${break_m1[@]}" --test 'exit 1' --no-ledger "$@" | sed -n 's/^witness check: per-mutant limit \([0-9]*\) s.*/\1/p'; }
check "no flags did not give the 240 s default: '$(limit_of)'" [ "$(limit_of)" = 240 ]
check "the default limit's notice does not say no baseline was given" \
  bash -c 'grep -q "no --baseline-seconds given" <<<"$1"' _ "$(run "$repo" --id lim2 "${break_m1[@]}" --test 'exit 1' --no-ledger)"
check "baseline 10 s did not give the 60 s floor" [ "$(limit_of --baseline-seconds 10)" = 60 ]
check "baseline 100 s did not give 300 s" [ "$(limit_of --baseline-seconds 100)" = 300 ]

# --- #2904: a mutant that allocates without bound is killed at its memory cap, reads `red (oom)` ---
# The suite grows a list only when the mutation is in place, so the unmutated rerun stays under
# the cap. It writes its pid first, so the test can see that nothing outlived the run, and stops
# at 1G with a plain failure, so only a cap below that (the --memory given) reads as an oom.
ml="$scratch/memory.jsonl"
grow="python3 -c 'import os, sys; open(\"$scratch/oom.pid\", \"w\").write(str(os.getpid())); x = []
while len(x) < 1024: x.append(bytearray(1 << 20))
sys.exit(\"grew to 1G under the cap\")'"
oom_test="if grep -q '1 == 2' m1.py; then $grow; else echo 'unmutated: under the cap'; fi"
t_start=$(date +%s)
out="$(run "$repo" --id oom1 "${break_m1[@]}" --test "$oom_test" --memory 64M --timeout 60 --repo skills --ticket 5 --ledger "$ml")" ||
  { echo "FAIL: the over-cap run exited non-zero" >&2; echo "$out" >&2; fail=1; }
check "a 64M cap let the growing mutant run $(( $(date +%s) - t_start )) s" [ $(( $(date +%s) - t_start )) -lt 30 ]
check "the over-cap mutant was not reported 'red (oom)': $out" grep -q '^oom1: red (oom)' <<<"$out"
check "the over-cap mutant's ledger row is '$(row_field "$ml" oom1 outcome oom)', wanted 'red True'" [ "$(row_field "$ml" oom1 outcome oom)" = "red True" ]
op="$(cat "$scratch/oom.pid" 2>/dev/null || true)"
if [ -z "$op" ]; then echo "FAIL: the growing mutant never started" >&2; fail=1
elif kill -0 "$op" 2>/dev/null; then echo "FAIL: the growing mutant $op outlived the run" >&2; kill -KILL "$op" 2>/dev/null || true; fail=1; fi
# A suite that goes over the cap unmutated too: a cap kill then says nothing, so the check stops.
rc=0
out="$(run "$repo" --id oom2 "${break_m1[@]}" --test "$grow" --memory 64M --timeout 60 --repo skills --ticket 5 --ledger "$ml")" || rc=$?
check "a suite over the cap unmutated did not stop the check with exit 5 (exit $rc): $out" [ "$rc" -eq 5 ]
check "the stop does not name the 64M cap: $out" grep -q 'unmutated suite also goes over the 64M memory cap' <<<"$out"
check "the over-cap baseline was reported as a red" bash -c '! grep -q "^oom2: red" <<<"$1"' _ "$out"
check "the over-cap baseline wrote a ledger row" [ "$(row_field "$ml" oom2 outcome)" = MISSING ]
check "the over-cap baseline left worktrees registered" [ "$(trees)" -eq 2 ]
# job-run's admission refusing the run (a box with no free memory, faked through its meminfo) is
# unknown, never red, though the refusal exits 1 with a message.
printf 'MemTotal: 1000 kB\nMemFree: 1000 kB\nMemAvailable: 1000 kB\n' >"$scratch/meminfo"
t_start=$(date +%s)
out="$(JOB_RUN_MEMINFO="$scratch/meminfo" run "$repo" --id nomem1 "${break_m1[@]}" --test 'echo RAN; exit 1' --memory 64M --await-memory 1 --repo skills --ticket 5 --ledger "$ml")" || true
check "a 1 s wait for memory took $(( $(date +%s) - t_start )) s" [ $(( $(date +%s) - t_start )) -lt 30 ]
check "an admission refusal was not reported 'unknown (no memory)': $out" grep -q '^nomem1: unknown (no memory)' <<<"$out"
check "the refused suite ran anyway" bash -c '! grep -q "| RAN" <<<"$1"' _ "$out"
check "the refusal's ledger row is not unknown" [ "$(row_field "$ml" nomem1 outcome)" = unknown ]
# --memory takes job-run's spelling and never 0, which would run the mutant uncapped.
for bad in 0 4 4K abc 12345678M; do
  rc=0; run "$repo" --id badmem "${break_m1[@]}" --test 'exit 1' --no-ledger --memory "$bad" >/dev/null || rc=$?
  check "--memory '$bad' was not refused with exit 2 (exit $rc)" [ "$rc" -eq 2 ]
done
for bad in 0 7201 abc; do
  rc=0; run "$repo" --id badwait "${break_m1[@]}" --test 'exit 1' --no-ledger --await-memory "$bad" >/dev/null || rc=$?
  check "--await-memory '$bad' was not refused with exit 2 (exit $rc)" [ "$rc" -eq 2 ]
done
# The unmutated rerun gets the file back newer than anything the mutant's run built: a suite
# that rebuilds only from a newer source (make, cargo) would otherwise rerun the mutant's build.
stale="if [ -e $scratch/built ] && [ ! m1.py -nt $scratch/built ]; then echo 'stale build reused'; $grow
elif grep -q '1 == 2' m1.py; then : >$scratch/built; $grow
else echo 'rebuilt unmutated: under the cap'; fi"
out="$(run "$repo" --id mt1 "${break_m1[@]}" --test "$stale" --memory 64M --timeout 60 --no-ledger)" || true
check "the rerun reused the mutant's build (file restored with its old mtime): $out" grep -q '^mt1: red (oom)' <<<"$out"
# A suite that prints a lot is not slowed by job-run's copy of its output, which would count
# against the time limit: 300000 lines are a plain red well inside 10 s.
out="$(run "$repo" --id loud1 "${break_m1[@]}" --test 'seq 1 300000; exit 1' --timeout 10 --no-ledger)" || true
check "a suite printing 300000 lines did not finish inside its 10 s limit" bash -c 'grep -q "^loud1: red —" <<<"$1"' _ "$out"
# A kill job-run cannot attribute (systemd did not answer what killed the scope) is unknown, never
# a red: the cap may be what killed it. The shim fails only that question.
mkdir -p "$scratch/bin-noresult"
printf '#!/usr/bin/env bash\ncase "$*" in *Result*) exit 1 ;; esac\nexec %q "$@"\n' "$(command -v systemctl)" >"$scratch/bin-noresult/systemctl"
chmod +x "$scratch/bin-noresult/systemctl"; cp "$scratch/bin/ps" "$scratch/bin-noresult/ps"
out="$(shim="$scratch/bin-noresult" run "$repo" --id unat1 "${break_m1[@]}" --test "$oom_test" --memory 64M --timeout 60 --no-ledger)" || true
systemctl --user reset-failed 'job-run-*-witness-*-unat1.scope' 2>/dev/null || true
check "a kill job-run could not attribute was not reported unknown: $out" \
  bash -c 'grep -q "^unat1: unknown — the suite was killed" <<<"$1"' _ "$out"
# Every capped run so far left no job-run directory behind in the scratch HOME.
check "job-run run directories were left: $(ls "$home/.cache/agent-jobs" 2>&1)" \
  bash -c '! ls "$1" 2>/dev/null | grep -q .' _ "$home/.cache/agent-jobs"
# job-run refusing for a reason other than memory (no user systemd to apply the cap) is unknown,
# though it exits 1 with a message, and never `(no memory)`.
out="$(DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent XDG_RUNTIME_DIR=/nonexistent run "$repo" --id nocap1 "${break_m1[@]}" --test 'echo RAN; exit 1' --memory 64M --no-ledger)" || true
check "a job-run refusal was not reported plain unknown: $out" \
  bash -c 'grep -q "^nocap1: unknown — job-run did not start" <<<"$1" && ! grep -q "| RAN" <<<"$1"' _ "$out"
# The suite sees no user bus, so a browser it starts cannot leave the cap (#2896), and no session
# id, so job-wake never wakes the reviewing session for a mutant.
out="$(CLAUDE_CODE_SESSION_ID=sid-witness run "$repo" --id env1 "${break_m1[@]}" --no-ledger \
  --test 'echo "bus=${DBUS_SESSION_BUS_ADDRESS-unset} session=${CLAUDE_CODE_SESSION_ID-unset}"; exit 1')" || true
check "the suite saw a user bus or a session id: $out" grep -q '| bus=unix:path=/nonexistent session=unset$' <<<"$out"
check "the default cap is not 4G" bash -c 'grep -q "memory cap 4G$" <<<"$1"' _ "$(run "$repo" --id lim3 "${break_m1[@]}" --test 'exit 1' --no-ledger)"

finish multi-axis-code-review/witness-check-outcome.test.sh
