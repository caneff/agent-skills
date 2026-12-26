#!/usr/bin/env bash
set -uo pipefail
# shellcheck source=all-fixture.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/all-fixture.sh"
printed() { has "  $1"; } # a line of a failing suite's output, which tests/all.sh indents

# Concurrency: two suites that each wait for the other's marker finish only if
# they run at the same time. The same pair under one job is the control that
# shows the fixture can fail.
rendezvous() {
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

fresh
rm -f "$shadow/done"
printf '#!/usr/bin/env bash\nsleep 1; touch "%s/done"\n' "$shadow" >"$shadow/repo/a/a.test.sh"
printf '#!/usr/bin/env bash\n# all.sh: serial (test fixture)\n[ -e "%s/done" ] || { echo ran-before-concurrent; exit 1; }\n' "$shadow" >"$shadow/repo/b/b.test.sh"
out=$(cd "$shadow/repo" && TESTS_JOBS=4 bash tests/all.sh 2>&1); rc=$?
check "an 'all.sh: serial' suite runs after the concurrent ones finished" "$([ "$rc" = 0 ]; echo $?)"
# The control: a ends only after b has started and looked for `done`, so b
# starting early is shown by a handshake, not by a's one-second sleep.
rm -f "$shadow/done" "$shadow/b-checked"
cat >"$shadow/repo/a/a.test.sh" <<FIXTURE
#!/usr/bin/env bash
for _ in \$(seq 100); do [ -e "$shadow/b-checked" ] && break; sleep 0.1; done
touch "$shadow/done"
FIXTURE
cat >"$shadow/repo/b/b.test.sh" <<FIXTURE
#!/usr/bin/env bash
if [ -e "$shadow/done" ]; then touch "$shadow/b-checked"; exit 0; fi
touch "$shadow/b-checked"
echo ran-before-concurrent
exit 1
FIXTURE
out=$(cd "$shadow/repo" && TESTS_JOBS=4 bash tests/all.sh 2>&1); rc=$?
check "...and without the marker the same suite starts early and fails (the fixture can go red)" "$([ "$rc" = 1 ] && printed ran-before-concurrent; echo $?)"

# Five suites that each wait until all five are running cannot finish under the
# linked-worktree cap of 4.
peak_suites() {
  cat >"$1" <<FIXTURE
#!/usr/bin/env bash
touch "$shadow/up.\$\$"
for _ in \$(seq 150); do [ "\$(ls "$shadow"/up.* 2>/dev/null | wc -l)" -ge $2 ] && exit 0; sleep 0.1; done
echo never-reached-$2
exit 1
FIXTURE
}
fresh_many() {
  fresh; rm -f "$shadow"/up.*
  for i in $(seq "$1"); do mkdir -p "$shadow/repo/m$i"; peak_suites "$shadow/repo/m$i/m.test.sh" "$1"; done
  git -C "$shadow/repo" add -A; git -C "$shadow/repo" commit -qm many
}
# A stub nproc pins the core count at 32, so the uncapped default runs all five
# at once on any box and the cap case cannot pass for want of cores.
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

# Each call's commits carry their own clock, so two fixtures never share a sha by
# landing in the same second.
tick=1700000000
# two_failing [narrowed]: a and b both fail, t passes; sets $out and $rc.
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

# The burner counts its own process CPU time: a wall-clock loop would measure
# whatever the box gives it.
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

# A PATH without the tool: each directory that held it is replaced by a copy
# of links to everything else in it.
path_without() {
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
