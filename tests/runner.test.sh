#!/usr/bin/env bash
# Test for how `tests/all.sh` runs the suites it selected: concurrently, with
# `all.sh: serial` suites alone, under the TESTS_JOBS default, printing a failing
# suite's output in full and naming one that overran its CPU budget. Every case
# runs the real tests/all.sh in a shadow repo of fake suites (all-fixture.sh).
# Which suites `--changed` selects is changed.test.sh.
set -uo pipefail
# shellcheck source=all-fixture.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/all-fixture.sh"
printed() { has "  $1"; } # a line of a failing suite's output, which tests/all.sh indents

# Concurrency: two suites that each wait for the other's marker finish only if
# they run at the same time. The same pair under one job is the control that
# shows the fixture can fail.
rendezvous() { # <file> <my marker> <their marker>
  cat >"$1" <<FIXTURE
#!/usr/bin/env bash
# a mid-line mention of all.sh: serial must not make this suite serial
touch "$shadow/$2"
for _ in \$(seq 30); do [ -e "$shadow/$3" ] && exit 0; sleep 0.1; done
echo never-met
exit 1
FIXTURE
}
fresh; rendezvous "$shadow/repo/a/a.test.sh" mine theirs; rendezvous "$shadow/repo/b/b.test.sh" theirs mine
out=$(cd "$shadow/repo" && TESTS_JOBS=4 bash tests/all.sh 2>&1); rc=$?
check "two suites that need each other pass only because they ran concurrently" "$([ "$rc" = 0 ]; echo $?)"
rm -f "$shadow/mine" "$shadow/theirs"
out=$(cd "$shadow/repo" && TESTS_JOBS=1 bash tests/all.sh 2>&1); rc=$?
check "...and the same pair fails under one job (the fixture can go red)" "$([ "$rc" = 1 ] && printed never-met; echo $?)"
rm -f "$shadow/mine" "$shadow/theirs"

# A serial suite runs after the concurrent ones: the concurrent suite touches
# `done` as its last act, and the serial one fails unless `done` already exists.
fresh
rm -f "$shadow/done"
printf '#!/usr/bin/env bash\nsleep 1; touch "%s/done"\n' "$shadow" >"$shadow/repo/a/a.test.sh"
printf '#!/usr/bin/env bash\n# all.sh: serial (test fixture)\n[ -e "%s/done" ] || { echo ran-before-concurrent; exit 1; }\n' "$shadow" >"$shadow/repo/b/b.test.sh"
out=$(cd "$shadow/repo" && TESTS_JOBS=4 bash tests/all.sh 2>&1); rc=$?
check "an 'all.sh: serial' suite runs after the concurrent ones finished" "$([ "$rc" = 0 ]; echo $?)"
# Control: the same pair without the serial marker overlaps and goes red.
rm -f "$shadow/done"
sed -i '/all.sh: serial/d' "$shadow/repo/b/b.test.sh"
out=$(cd "$shadow/repo" && TESTS_JOBS=4 bash tests/all.sh 2>&1); rc=$?
check "...and without the marker the same suite starts early and fails (the fixture can go red)" "$([ "$rc" = 1 ] && printed ran-before-concurrent; echo $?)"

# TESTS_JOBS unset (#1808): a linked worktree is a worker's, and an undeclared
# nproc-wide run there is a parallel job charged at zero, so the default caps at
# 4 and says so. The primary checkout keeps nproc, and an explicit TESTS_JOBS
# wins in both. Four suites that each wait for the other three finish only when
# four ran at once, and five such suites cannot all be in flight under a cap of 4.
peak_suites() { # <file>: the suites a rendezvous run needs at once, one marker each
  cat >"$1" <<FIXTURE
#!/usr/bin/env bash
touch "$shadow/up.\$\$"
for _ in \$(seq 150); do [ "\$(ls "$shadow"/up.* 2>/dev/null | wc -l)" -ge $2 ] && exit 0; sleep 0.1; done
echo never-reached-$2
exit 1
FIXTURE
}
fresh_many() { # <k>: k suites that each wait until all k are running
  fresh; rm -f "$shadow"/up.*
  for i in $(seq "$1"); do mkdir -p "$shadow/repo/m$i"; peak_suites "$shadow/repo/m$i/m.test.sh" "$1"; done
  git -C "$shadow/repo" add -A; git -C "$shadow/repo" commit -qm many
}
# A stub nproc pins the core count at 32, so the uncapped default runs all five
# at once on any box and the cap case cannot pass for want of cores (C1).
mkdir -p "$shadow/bin"; printf '#!/bin/sh\necho 32\n' >"$shadow/bin/nproc"; chmod +x "$shadow/bin/nproc"
fresh_many 5
git -C "$shadow/repo" worktree add -q --detach "$shadow/linked" HEAD
out=$(cd "$shadow/linked" && PATH="$shadow/bin:$PATH" bash tests/all.sh 2>&1); rc=$?
check "an unset TESTS_JOBS in a linked worktree caps below five at once" "$([ "$rc" = 1 ] && printed never-reached-5; echo $?)"
check "...and says the cap and the declaration it owes" "$(grep -qE 'TESTS_JOBS unset in a linked worktree: capped at 4' <<<"$out"; echo $?)"
rm -f "$shadow"/up.*
out=$(cd "$shadow/linked" && PATH="$shadow/bin:$PATH" TESTS_JOBS=5 bash tests/all.sh 2>&1); rc=$?
check "an explicit TESTS_JOBS in a linked worktree is not capped" "$([ "$rc" = 0 ]; echo $?)"
check "...and prints no cap note" "$(! grep -q 'capped at' <<<"$out"; echo $?)"
rm -f "$shadow"/up.*
out=$(cd "$shadow/repo" && PATH="$shadow/bin:$PATH" bash tests/all.sh 2>&1); rc=$?
check "the primary checkout keeps the nproc default" "$([ "$rc" = 0 ]; echo $?)"
git -C "$shadow/repo" worktree remove --force "$shadow/linked"

fresh
printf '#!/usr/bin/env bash\nexit 1\n' >"$shadow/repo/a/a.test.sh"
printf '#!/usr/bin/env bash\ntouch "%s/later-ran"\n' "$shadow" >"$shadow/repo/b/b.test.sh"
rm -f "$shadow/later-ran"
out=$(cd "$shadow/repo" && TESTS_JOBS=1 bash tests/all.sh 2>&1); rc=$?
check "a failing suite stops the suites after it from starting" "$([ "$rc" = 1 ] && [ ! -e "$shadow/later-ran" ]; echo $?)"

# Two failing suites (#1984). The full seam stops at the first; a narrowed run
# (--changed) starts every selected suite and names every failure.
# Each call's commits carry their own clock, so two fixtures never share a sha
# by landing in the same second: a case that read one fixture's `base` in the
# next one passed on a fast box and failed across a second boundary (#2033).
tick=1700000000
# `two_failing [narrowed]`: a and b both fail, t passes; sets $out and $rc.
# `narrowed` runs `--changed` on this fixture's own base.
two_failing() {
  tick=$((tick + 100))
  local -x GIT_AUTHOR_DATE="@$tick +0000" GIT_COMMITTER_DATE="@$tick +0000"
  fresh
  printf '#!/usr/bin/env bash\necho a-output; exit 1\n' >"$shadow/repo/a/a.test.sh"
  printf '#!/usr/bin/env bash\necho b-output; exit 1\n' >"$shadow/repo/b/b.test.sh"
  git -C "$shadow/repo" add -A; git -C "$shadow/repo" commit -qm failing
  base=$(git -C "$shadow/repo" rev-parse HEAD)
  change a/x.txt; change b/y.txt
  local narrow=(); [ "${1:-}" = narrowed ] && narrow=(--changed "$base")
  out=$(cd "$shadow/repo" && TESTS_JOBS=1 bash tests/all.sh "${narrow[@]}" 2>&1); rc=$?
}
two_failing
check "the full seam with two failing suites stops after the first" "$([ "$rc" = 1 ] && has 'FAIL a/a.test.sh' && ! has 'FAIL b/b.test.sh' && ! grep -q b-output <<<"$out"; echo $?)"

# A failing suite's own `FAIL <case>` line is not a second failing suite to the
# nightly backstop's reader of the log (#3248).
fresh
printf '#!/usr/bin/env bash\necho "FAIL a case in it"; exit 1\n' >"$shadow/repo/a/a.test.sh"
(cd "$shadow/repo" && bash tests/all.sh >"$shadow/seam.log" 2>&1)
named=$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import seam_listing; print(seam_listing.failing_suites(sys.argv[2])[0])' "$root/implement" "$shadow/seam.log")
check "a failing suite that prints its own FAIL line is one failing suite" "$([ "$named" = "['a/a.test.sh']" ]; echo $?)"
two_failing narrowed
check "a narrowed run with two failing suites exits non-zero" "$([ "$rc" = 1 ]; echo $?)"
check "...runs both and prints each one's output" "$(grep -q a-output <<<"$out" && grep -q b-output <<<"$out"; echo $?)"
check "...and closes by naming every failed suite" "$(grep -qx 'failed suites: a/a.test.sh b/b.test.sh' <<<"$out"; echo $?)"
check "...with the passing suite still reported" "$(has_pass tests/t.test.sh; echo $?)"

# A suite that exits 0 but prints a failure line is a failure too, and is not also counted as a pass.
fresh
printf '#!/usr/bin/env bash\necho "FAIL inner"; exit 0\n' >"$shadow/repo/a/a.test.sh"
git -C "$shadow/repo" add -A; git -C "$shadow/repo" commit -qm sig; base=$(git -C "$shadow/repo" rev-parse HEAD)
change a/x.txt; change b/y.txt
out=$(cd "$shadow/repo" && TESTS_JOBS=1 bash tests/all.sh --changed "$base" 2>&1); rc=$?
check "a narrowed run reports an exit-0 suite with a failure line, once, and still runs the rest" "$([ "$rc" = 1 ] && has 'FAIL a/a.test.sh' && ! has_pass a/a.test.sh && has_pass b/b.test.sh && has 'failed suites: a/a.test.sh'; echo $?)"

fresh; change a/x.txt
out=$(cd "$shadow/repo" && TESTS_JOBS=1 bash tests/all.sh --changed "$base" 2>&1); rc=$?
check "a narrowed run where everything passes exits 0 with no failed-suites line" "$([ "$rc" = 0 ] && ! grep -q 'failed suites' <<<"$out"; echo $?)"
check "...and keeps its narrowed verdict line" "$(grep -qE '^2 of 3 suites passed \(narrowed' <<<"$out"; echo $?)"

fresh
printf '#!/usr/bin/env bash\necho line-one; echo line-two; exit 1\n' >"$shadow/repo/a/a.test.sh"
out=$(cd "$shadow/repo" && bash tests/all.sh 2>&1); rc=$?
check "a failing suite fails the run and prints all of its output" "$([ "$rc" = 1 ] && has 'FAIL a/a.test.sh' && printed line-one && printed line-two; echo $?)"

# The CPU budget (#1606): a suite that burns CPU past it is measured and named
# on its PASS line, and does not fail the run (load on a shared box inflates CPU
# time, so a pass/fail line on it was flaky). The nightly backstop reports the
# overruns. The burner counts its own process CPU time (a wall-clock loop would
# measure whatever the box gives it). `TESTS_CPU_BUDGET` only lowers a budget.
fresh
cat >"$shadow/repo/a/a.test.sh" <<'FIXTURE'
#!/usr/bin/env bash
python3 - <<'PY'
import time
t = time.process_time()
while time.process_time() - t < 2:
    pass
PY
FIXTURE
out=$(cd "$shadow/repo" && TESTS_CPU_BUDGET=1 bash tests/all.sh 2>&1); rc=$?
check "a suite over its CPU budget passes the run" "$([ "$rc" = 0 ] && has_pass a/a.test.sh; echo $?)"
check "...its PASS line names its CPU time and its budget" "$(grep -qE '^PASS a/a.test.sh \([0-9.]+s cpu, over its 1s budget\)$' <<<"$out"; echo $?)"
check "...and the run does not print a FAIL line" "$(grep -q '^FAIL' <<<"$out"; [ $? = 1 ]; echo $?)"
out=$(cd "$shadow/repo" && bash tests/all.sh 2>&1); rc=$?
check "the same suite within the default budget passes, its CPU time on the PASS line" "$([ "$rc" = 0 ] && has_pass a/a.test.sh && ! grep -q 'over its' <<<"$out"; echo $?)"

# The preflights name a missing tool (#3100). A PATH without the tool: every PATH
# directory, with the tool's own links left out of a copy of the one that held it.
path_without() { # <tool>
  local d out=() copy n=0
  IFS=: read -ra dirs <<<"$PATH"
  for d in "${dirs[@]}"; do
    if [ -e "$d/$1" ]; then
      n=$((n + 1)); copy="$shadow/nopath-$1-$n"; mkdir -p "$copy"
      for f in "$d"/*; do [ "$(basename "$f")" = "$1" ] || ln -sf "$f" "$copy/"; done
      out+=("$copy")
    else out+=("$d"); fi
  done
  (IFS=:; echo "${out[*]}")
}
fresh
mkdir -p "$shadow/repo/crate" "$shadow/repo/flow/mods/m/.claude-plugin"
printf '[package]\nname = "x"\n' >"$shadow/repo/crate/Cargo.toml"
echo '{}' >"$shadow/repo/flow/mods/m/.claude-plugin/plugin.json"
git -C "$shadow/repo" add -A; git -C "$shadow/repo" commit -qm "a crate and a mod"
nocargo=$(path_without cargo); noclaude=$(path_without claude)
out=$(cd "$shadow/repo" && PATH="$nocargo" bash tests/all.sh 2>&1); rc=$?
check "a tracked Cargo.toml and no cargo on PATH names the preflight and exits 1" "$([ "$rc" = 1 ] && grep -q 'cargo is not on PATH' <<<"$out"; echo $?)"
base=$(git -C "$shadow/repo" rev-parse HEAD); change a/a.test.sh
out=$(cd "$shadow/repo" && PATH="$nocargo" bash tests/all.sh --changed "$base" 2>&1); rc=$?
check "a narrowed run that selects no Cargo suite does not need cargo" "$([ "$rc" = 0 ] && ! grep -q 'cargo is not on PATH' <<<"$out"; echo $?)"
out=$(cd "$shadow/repo" && PATH="$noclaude" bash tests/all.sh --changed "$base" 2>&1); rc=$?
check "a narrowed run that selects no mod does not need claude" "$([ "$rc" = 0 ] && ! grep -q 'claude is not on PATH' <<<"$out"; echo $?)"
mkdir -p "$shadow/stub"; printf '#!/bin/sh\nexit 0\n' >"$shadow/stub/cargo"; chmod +x "$shadow/stub/cargo"
out=$(cd "$shadow/repo" && PATH="$shadow/stub:$noclaude" bash tests/all.sh 2>&1); rc=$?
check "a full run with a tracked mod and no claude names the preflight and exits 1" "$([ "$rc" = 1 ] && grep -q 'claude is not on PATH' <<<"$out"; echo $?)"

exit $fail
