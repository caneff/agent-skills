#!/usr/bin/env bash
# Test for `tests/all.sh --changed <base>`: it keeps the suites under the
# directories the diff touches plus `tests/`, widens to everything for a diff it
# cannot pin to a directory with suites, and the runner runs suites
# concurrently, reports them in order, marks `all.sh: serial` suites to run
# alone, and prints a failing suite's output in full. Every case runs the real
# tests/all.sh in a shadow repo of fake suites, so nothing here reads this one.
set -uo pipefail
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES
# The cases set these themselves; a caller's value would change what the inner
# tests/all.sh runs do.
unset TESTS_JOBS TESTS_CPU_BUDGET
root=$(git rev-parse --show-toplevel) || exit 1
shadow=$(mktemp -d) || { echo "FAIL: mktemp -d"; exit 1; }
trap 'rm -rf "$shadow"' EXIT
fail=0
check() { # <name> <0|1 condition status>
  if [ "$2" = 0 ]; then echo "ok   $1"; else echo "  FAIL $1"; fail=1; fi
}
has() { grep -qxF "$1" <<<"$out"; }
has_pass() { grep -qE "^PASS $1 \(" <<<"$out"; } # a PASS line ends in the suite's CPU time

# A fresh shadow: suites a/ and b/ (one each), tests/ (one), c/ with no suite.
# `base` is the commit before any case's change.
fresh() {
  rm -rf "$shadow/repo"; mkdir -p "$shadow/repo/tests" "$shadow/repo/a" "$shadow/repo/b" "$shadow/repo/c"
  cp "$root/tests/all.sh" "$root/tests/suite-edges.py" "$shadow/repo/tests/"
  for f in a/a.test.sh b/b.test.sh tests/t.test.sh; do printf '#!/usr/bin/env bash\nexit 0\n' >"$shadow/repo/$f"; done
  echo c >"$shadow/repo/c/note.md"; echo r >"$shadow/repo/README.md"
  git -C "$shadow/repo" init -q
  . "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/fixture-identity.sh"
  fixture_identity "$shadow/repo" "$shadow" || exit 2
  git -C "$shadow/repo" add -A
  git -C "$shadow/repo" commit -qm base
  base=$(git -C "$shadow/repo" rev-parse HEAD)
}
change() {
  mkdir -p "$(dirname "$shadow/repo/$1")"; echo "$RANDOM" >>"$shadow/repo/$1"
  git -C "$shadow/repo" add -A; git -C "$shadow/repo" commit -qm change
}
list() { out=$(cd "$shadow/repo" && bash tests/all.sh --list --changed "$base" 2>&1); rc=$?; }

fresh; change a/x.txt; list
check "a diff inside one directory lists that directory's suites" "$(has a/a.test.sh; echo $?)"
check "...and the repo-wide checks under tests/" "$(has tests/t.test.sh; echo $?)"
check "...and not another directory's suites" "$(has b/b.test.sh; echo $((1 - $?)))"

fresh; change a/x.txt; change b/y.txt; list
check "a diff in two directories lists both" "$(has a/a.test.sh && has b/b.test.sh; echo $?)"

fresh; change tests/all.sh; list
check "a diff touching tests/all.sh lists everything" "$(has a/a.test.sh && has b/b.test.sh && has tests/t.test.sh; echo $?)"

fresh; change README.md; list
check "a root file no suite directory owns lists everything" "$(has a/a.test.sh && has b/b.test.sh; echo $?)"

fresh; change c/note.txt; list
check "a non-Markdown file in a directory with no suites lists everything" "$(has a/a.test.sh && has b/b.test.sh; echo $?)"
fresh; change a/pic.png; list
check "a file type the selector does not know, in a directory with suites, lists everything" "$(has b/b.test.sh; echo $?)"
fresh; change a/noext; list
check "a file with no extension, in a directory with suites, lists everything" "$(has b/b.test.sh; echo $?)"
fresh; change tests/suite-edges.py; list
check "a diff touching the edge finder lists everything" "$(has a/a.test.sh && has b/b.test.sh; echo $?)"

# A Markdown-only diff in a directory with no suites runs the prose checks only.
prose_fresh() { # a prose-check suite under tests/, a plain one beside it
  fresh; printf '#!/usr/bin/env bash\n# all.sh: prose-check (reads Markdown)\nexit 0\n' >"$shadow/repo/tests/p.test.sh"
  git -C "$shadow/repo" add -A; git -C "$shadow/repo" commit -qm prose; base=$(git -C "$shadow/repo" rev-parse HEAD)
}
prose_fresh; change c/note.md; list
check "Markdown only in a directory with no suites lists the prose checks" "$(has tests/p.test.sh; echo $?)"
check "...and not the other suites, under tests/ or elsewhere" "$(! has tests/t.test.sh && ! has a/a.test.sh && ! has b/b.test.sh; echo $?)"
out=$(cd "$shadow/repo" && bash tests/all.sh --changed "$base" 2>&1)
check "...and says it narrowed to the prose checks" "$(grep -q 'changed suites: Markdown only, in directories with no suites: the prose checks' <<<"$out"; echo $?)"
prose_fresh; printf '#!/usr/bin/env bash\n# all.sh: repo-wide (reads the tree)\nexit 0\n' >"$shadow/repo/tests/w.test.sh"
git -C "$shadow/repo" add -A; git -C "$shadow/repo" commit -qm wide; base=$(git -C "$shadow/repo" rev-parse HEAD); change c/note.md; list
check "...and a repo-wide suite is kept beside them" "$(has tests/w.test.sh && has tests/p.test.sh; echo $?)"
prose_fresh; change c/note.md; change a/x.txt; list
check "Markdown beside a change in a directory with suites is an ordinary narrowed run" "$(has a/a.test.sh && has tests/t.test.sh; echo $?)"
fresh; change c/note.md; list
check "a Markdown-only diff with no prose-check suite lists everything, never nothing" "$(has a/a.test.sh && has b/b.test.sh && has tests/t.test.sh; echo $?)"
fresh; printf '#!/usr/bin/env bash\n# all.sh: repo-wide (reads the tree)\nexit 0\n' >"$shadow/repo/tests/w.test.sh"
git -C "$shadow/repo" add -A; git -C "$shadow/repo" commit -qm wide; base=$(git -C "$shadow/repo" rev-parse HEAD); change c/note.md; list
check "...even when a repo-wide suite exists, which is not a prose check" "$(has a/a.test.sh && has b/b.test.sh; echo $?)"
fresh; change c/note.md; list
check "--list reports why it widened, on stderr beside the labels" "$(grep -q 'full suite: no suite is marked' <<<"$out"; echo $?)"

fresh; list
check "an empty diff lists only the repo-wide checks" "$(has tests/t.test.sh && ! has a/a.test.sh; echo $?)"

fresh; change a/x.txt
out=$(cd "$shadow/repo" && bash tests/all.sh --list --changed no-such-ref 2>&1); rc=$?
check "an unreadable base exits 2 instead of selecting nothing" "$([ "$rc" = 2 ]; echo $?)"
out=$(cd "$shadow/repo" && bash tests/all.sh --changed no-such-ref 2>&1); rc=$?
check "...on a run too, which must not report 0 suites and exit 0" "$([ "$rc" = 2 ] && ! grep -q 'suites passed' <<<"$out"; echo $?)"

fresh; change a/x.txt
out=$(cd "$shadow/repo" && bash tests/all.sh --changed "$base" 2>&1); rc=$?
check "a --changed run passes and runs the narrowed set" "$([ "$rc" = 0 ] && has_pass a/a.test.sh && has_pass tests/t.test.sh && ! has_pass b/b.test.sh; echo $?)"
check "...and says which scope it chose" "$(has 'changed suites: a + tests'; echo $?)"

# A narrowed green says it was narrowed (defect class 1): the final line
# carries both counts and the scope, where a full green keeps its plain line.
check "a narrowed run's last line says N of M and what it narrowed to" "$(grep -qxF '2 of 3 suites passed (narrowed: a + tests)' <<<"$out"; echo $?)"
fresh
out=$(cd "$shadow/repo" && bash tests/all.sh 2>&1); rc=$?
check "a full run keeps the plain '3 suites passed' line" "$([ "$rc" = 0 ] && grep -qxF '3 suites passed' <<<"$out"; echo $?)"
fresh; echo "# touched" >>"$shadow/repo/tests/all.sh"; git -C "$shadow/repo" commit -qam touch
out=$(cd "$shadow/repo" && bash tests/all.sh --changed "$base" 2>&1); rc=$?
check "a --changed run that widened to the full suite prints the plain line" "$([ "$rc" = 0 ] && grep -qxF '3 suites passed' <<<"$out"; echo $?)"

# Cross-directory edges: a change to the directory a suite loads from keeps
# that suite's directory.
edge() { # <file> <line>: commit a tracked file whose line reaches another directory
  mkdir -p "$(dirname "$shadow/repo/$1")"; printf '%s\n' "$2" >"$shadow/repo/$1"
  git -C "$shadow/repo" add -A; git -C "$shadow/repo" commit -qm "edge $1"; base=$(git -C "$shadow/repo" rev-parse HEAD)
}
fresh; edge b/lib.py 'sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "a"))'; change a/x.txt; list
check "a sys.path line into a/ keeps b/'s suites when only a/ changes" "$(has b/b.test.sh; echo $?)"
fresh; edge b/b.test.sh 'cat "$here/../a/x.txt"'; change a/x.txt; list
check "a '\$here/../a/' read in a shell suite keeps b/'s suites" "$(has b/b.test.sh; echo $?)"
fresh; edge b/b.test.sh '# reads $here/../a/x.txt'; change a/x.txt; list
check "a comment naming a/ is not an edge" "$(has b/b.test.sh; echo $((1 - $?)))"
fresh; edge b/lib.py '"""Loads ../a/x.txt."""'; change a/x.txt; list
check "a docstring naming a/ is not an edge" "$(has b/b.test.sh; echo $((1 - $?)))"
fresh; edge b/lib.py 'git("commit", "-qm", "reads ../a/x.txt")'; change a/x.txt; list
check "a commit message naming a/ is not an edge" "$(has b/b.test.sh; echo $((1 - $?)))"
fresh; mkdir -p "$shadow/repo/a/deep"; echo 1 >"$shadow/repo/a/deep/f.txt"; git -C "$shadow/repo" add -A; git -C "$shadow/repo" commit -qm deep
edge b/lib.py 'DATA = os.path.join(HERE, "..", "a", "deep", "f.txt")'; change a/x.txt; list
check "an edge to a file does not run for a change to another file of that directory" "$(has b/b.test.sh; echo $((1 - $?)))"
change a/deep/f.txt; list
check "...and runs for a change to the file itself" "$(has b/b.test.sh; echo $?)"
fresh; edge b/b.test.sh '. "$here/../tests/helper.sh"'; change tests/helper.sh; list
check "a sourced tests/ helper keeps the suites that source it" "$(has b/b.test.sh; echo $?)"
fresh; edge b/lib.py 'sys.path.insert(0, os.path.join(HERE, "..", "a"))'; change b/y.txt; list
check "a change in the dependent alone does not pull in its dependency" "$(has a/a.test.sh; echo $((1 - $?)))"
fresh; mkdir -p "$shadow/repo/d"; printf '#!/usr/bin/env bash\nexit 0\n' >"$shadow/repo/d/d.test.sh"
git -C "$shadow/repo" add -A; git -C "$shadow/repo" commit -qm d
edge b/lib.py 'sys.path.insert(0, os.path.join(HERE, "..", "a"))'; edge d/lib.py 'sys.path.insert(0, os.path.join(HERE, "..", "b"))'; change a/x.txt; list
check "edges chain: a/ -> b/ -> d/" "$(has d/d.test.sh; echo $?)"
check "...and the widening is reported" "$(grep -q 'cross-directory edges widen a to:' <<<"$(cd "$shadow/repo" && bash tests/all.sh --changed "$base" 2>&1)"; echo $?)"

fresh; mkdir -p "$shadow/repo/b"; printf 'sys.path.insert(0, os.path.join(HERE,\n                                os.pardir, "a"))\n' >"$shadow/repo/b/split.py"
git -C "$shadow/repo" add -A; git -C "$shadow/repo" commit -qm split; base=$(git -C "$shadow/repo" rev-parse HEAD); change a/x.txt; list
check "a sys.path call split over two lines (os.pardir) is still an edge" "$(has b/b.test.sh; echo $?)"
fresh; edge b/lib.py 'LABEL = "a"  # a word that names a directory, not a path to it'; change a/x.txt; list
check "a bare quoted word naming a directory is not an edge" "$(has b/b.test.sh; echo $((1 - $?)))"

# A suite that reads the whole tree says so and is always kept.
fresh; printf '#!/usr/bin/env bash\n# all.sh: repo-wide (scans every tracked file)\nexit 0\n' >"$shadow/repo/b/b.test.sh"
git -C "$shadow/repo" add -A; git -C "$shadow/repo" commit -qm wide; base=$(git -C "$shadow/repo" rev-parse HEAD); change a/x.txt; list
check "a '# all.sh: repo-wide' suite is kept whatever directory changed" "$(has b/b.test.sh; echo $?)"
fresh; printf '#!/usr/bin/env bash\n# a mid-file mention of all.sh: repo-wide does not count\nexit 0\n' >"$shadow/repo/b/b.test.sh"
git -C "$shadow/repo" add -A; git -C "$shadow/repo" commit -qm notwide; base=$(git -C "$shadow/repo" rev-parse HEAD); change a/x.txt; list
check "...and an unmarked suite is not" "$(has b/b.test.sh; echo $((1 - $?)))"

fresh; printf '#!/usr/bin/env python3\nimport sys\nsys.exit(3)\n' >"$shadow/repo/tests/suite-edges.py"; change a/x.txt; list
check "a failing edge scan lists everything" "$([ "$rc" = 0 ] && has a/a.test.sh && has b/b.test.sh; echo $?)"
out=$(cd "$shadow/repo" && bash tests/all.sh --changed "$base" 2>&1)
check "...and says the edge finder gave no answer" "$(grep -q 'full suite: the edge finder gave no answer' <<<"$out"; echo $?)"
fresh; printf '#!/usr/bin/env python3\nprint("a")\nprint("b")\n' >"$shadow/repo/tests/suite-edges.py"; change a/x.txt; list
check "an edge scan that prints no verdict line lists everything" "$([ "$rc" = 0 ] && has b/b.test.sh; echo $?)"
out=$(cd "$shadow/repo" && bash tests/all.sh --changed "$base" 2>&1)
check "...and says it got no verdict" "$(grep -q 'full suite: the edge finder gave no verdict' <<<"$out"; echo $?)"
fresh; printf '#!/usr/bin/env python3\n' >"$shadow/repo/tests/suite-edges.py"; change a/x.txt; list
check "an edge scan that exits 0 and prints nothing lists everything" "$([ "$rc" = 0 ] && has b/b.test.sh; echo $?)"
fresh; printf '#!/usr/bin/env python3\nprint("dirs\\ta")\nprint("b")\n' >"$shadow/repo/tests/suite-edges.py"; change a/x.txt; list
check "a verdict line followed by a second line is no answer: b/ is not dropped" "$([ "$rc" = 0 ] && has b/b.test.sh; echo $?)"
fresh; printf '#!/usr/bin/env python3\nprint("dirs")\n' >"$shadow/repo/tests/suite-edges.py"; change a/x.txt; list
check "a verdict word without its directory list is no answer either" "$([ "$rc" = 0 ] && has b/b.test.sh; echo $?)"
fresh; printf '#!/usr/bin/env python3\nprint("dirs\\t")\n' >"$shadow/repo/tests/suite-edges.py"; change a/x.txt; list
check "...while a well-formed empty list keeps only the repo-wide checks" "$([ "$rc" = 0 ] && has tests/t.test.sh && ! has b/b.test.sh; echo $?)"
fresh; change a/x.txt; printf 'a/x.txt\nb/y.txt\n' >"$shadow/files.txt"
out=$(cd "$shadow/repo" && bash tests/all.sh --list --files "$shadow/files.txt" 2>&1)
check "--list --files names what a change to those paths would run" "$(has a/a.test.sh && has b/b.test.sh && has tests/t.test.sh; echo $?)"
fresh; rm "$shadow/repo/tests/suite-edges.py"; change a/x.txt; list
check "a missing edge scanner lists everything" "$([ "$rc" = 0 ] && has b/b.test.sh; echo $?)"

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
check "...and the same pair fails under one job (the fixture can go red)" "$([ "$rc" = 1 ] && has never-met; echo $?)"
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
check "...and without the marker the same suite starts early and fails (the fixture can go red)" "$([ "$rc" = 1 ] && has ran-before-concurrent; echo $?)"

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
check "an unset TESTS_JOBS in a linked worktree caps below five at once" "$([ "$rc" = 1 ] && has never-reached-5; echo $?)"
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
two_failing() { # [narrowed]: a and b both fail, t passes; sets $out and $rc. `narrowed` runs `--changed` on this fixture's own base
  tick=$((tick + 100)); export GIT_AUTHOR_DATE="@$tick +0000" GIT_COMMITTER_DATE="@$tick +0000"
  fresh
  printf '#!/usr/bin/env bash\necho a-output; exit 1\n' >"$shadow/repo/a/a.test.sh"
  printf '#!/usr/bin/env bash\necho b-output; exit 1\n' >"$shadow/repo/b/b.test.sh"
  git -C "$shadow/repo" add -A; git -C "$shadow/repo" commit -qm failing
  base=$(git -C "$shadow/repo" rev-parse HEAD)
  change a/x.txt; change b/y.txt
  local narrow=(); [ "${1:-}" = narrowed ] && narrow=(--changed "$base")
  out=$(cd "$shadow/repo" && TESTS_JOBS=1 bash tests/all.sh "${narrow[@]}" 2>&1); rc=$?
  unset GIT_AUTHOR_DATE GIT_COMMITTER_DATE
}
two_failing
check "the full seam with two failing suites stops after the first" "$([ "$rc" = 1 ] && has 'FAIL a/a.test.sh' && ! has 'FAIL b/b.test.sh' && ! grep -q b-output <<<"$out"; echo $?)"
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
check "a failing suite fails the run and prints all of its output" "$([ "$rc" = 1 ] && has 'FAIL a/a.test.sh' && has line-one && has line-two; echo $?)"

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

exit $fail
