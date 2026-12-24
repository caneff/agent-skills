#!/usr/bin/env bash
# Test for `tests/all.sh --changed <base>`: it keeps the suites under the
# directories the diff touches plus `tests/`, and widens to everything for a diff
# it cannot pin to a directory with suites. Every case runs the real tests/all.sh
# in a shadow repo of fake suites (all-fixture.sh). What the runner does with the
# suites it selected is runner.test.sh.
set -uo pipefail
# shellcheck source=all-fixture.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/all-fixture.sh"
list() { out=$(cd "$shadow/repo" && bash tests/all.sh --list --changed "$base" 2>&1); rc=$?; }

fresh; change a/x.txt; list
check "a diff inside one directory lists that directory's suites" "$(has a/a.test.sh; echo $?)"
check "...and the repo-wide checks under tests/" "$(has tests/t.test.sh; echo $?)"
check "...and not another directory's suites" "$(has b/b.test.sh; echo $((1 - $?)))"

fresh; change a/x.txt; change b/y.txt; list
check "a diff in two directories lists both" "$(has a/a.test.sh && has b/b.test.sh; echo $?)"

fresh; change tests/all.sh; list
check "a diff touching tests/all.sh lists everything" "$(has a/a.test.sh && has b/b.test.sh && has tests/t.test.sh; echo $?)"

fresh; change root.toml; list
check "a root file no suite directory owns lists everything" "$(has a/a.test.sh && has b/b.test.sh; echo $?)"

fresh; change c/note.txt; list
check "a file in a directory with no suites, and no suite marked repo-wide, lists everything, never nothing" "$(has a/a.test.sh && has b/b.test.sh; echo $?)"
wide_fresh() { # a repo-wide suite in b/, and a prose check beside tests/'s plain one
  fresh; printf '#!/usr/bin/env bash\n# all.sh: repo-wide (reads the tree)\nexit 0\n' >"$shadow/repo/b/w.test.sh"
  printf '#!/usr/bin/env bash\n# all.sh: prose-check (reads Markdown)\nexit 0\n' >"$shadow/repo/tests/p.test.sh"
  mkdir -p "$shadow/repo/flow/lane"; echo '# a crate' >"$shadow/repo/flow/lane/Cargo.toml"
  printf '#!/usr/bin/env bash\nexit 0\n' >"$shadow/repo/flow/f.test.sh"
  printf '# old\nx=1\n' >"$shadow/repo/a/x.sh"
  git -C "$shadow/repo" add -A; git -C "$shadow/repo" commit -qm wide; base=$(git -C "$shadow/repo" rev-parse HEAD)
}
suites_listed() { grep -E '(\.test\.sh|Cargo\.toml)$' <<<"$out" | sort | tr '\n' ' '; }
wide_fresh; change c/note.txt; list
check "a file in a directory with no suites lists the repo-wide suites alone" "$([ "$(suites_listed)" = "b/w.test.sh " ]; echo $?)"
wide_fresh; printf '# new\nx=1\n' >"$shadow/repo/a/x.sh"; git -C "$shadow/repo" commit -qam comment; list
check "a comment-only change lists the repo-wide suites alone" "$([ "$(suites_listed)" = "b/w.test.sh " ]; echo $?)"
wide_fresh; change README.md; list
check "root Markdown lists the prose checks and the repo-wide suites alone" "$([ "$(suites_listed)" = "b/w.test.sh tests/p.test.sh " ]; echo $?)"
wide_fresh; change flow/x.txt; list
check "a slow suite is held back from a change beside its folder" "$(has flow/f.test.sh && ! has flow/lane/Cargo.toml; echo $?)"
check "...and the scope line counts it" "$(grep -qF 'changed suites: flow - 1 slow + tests' <<<"$out"; echo $?)"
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
check "...and says it narrowed to the prose checks" "$(grep -q 'changed suites: Markdown, and nothing in a directory with suites: the prose checks' <<<"$out"; echo $?)"
prose_fresh; printf '#!/usr/bin/env bash\n# all.sh: repo-wide (reads the tree)\nexit 0\n' >"$shadow/repo/tests/w.test.sh"
git -C "$shadow/repo" add -A; git -C "$shadow/repo" commit -qm wide; base=$(git -C "$shadow/repo" rev-parse HEAD); change c/note.md; list
check "...and a repo-wide suite is kept beside them" "$(has tests/w.test.sh && has tests/p.test.sh; echo $?)"
prose_fresh; printf 'cat "$root/c/note.md"\n' >"$shadow/repo/b/b.test.sh"
git -C "$shadow/repo" add -A; git -C "$shadow/repo" commit -qm reads; base=$(git -C "$shadow/repo" rev-parse HEAD); change c/note.md; list
check "...and a suite elsewhere that reaches the Markdown is kept, alone" "$(has b/b.test.sh && has tests/p.test.sh && ! has a/a.test.sh; echo $?)"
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
fresh; echo ": touched" >>"$shadow/repo/tests/all.sh"; git -C "$shadow/repo" commit -qam touch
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
fresh; echo x >"$shadow/repo/a/x.txt"; edge b/b.test.sh 'cat "$here/../a/x.txt"'
git -C "$shadow/repo" rm -q a/x.txt; git -C "$shadow/repo" commit -qm gone; list
check "deleting a file keeps the suite that still names it" "$(has b/b.test.sh; echo $?)"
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

fresh; printf '#!/usr/bin/env bash\nexit 0\n' >"$shadow/repo/b/apart.test.sh"
edge b/b.test.sh 'cat "$here/../a/x.txt" >/dev/null || exit 1'; change a/x.txt; list
check "an edge keeps the suite that reaches the file and not another suite beside it" "$(has b/b.test.sh && ! has b/apart.test.sh; echo $?)"
out=$(cd "$shadow/repo" && here=b bash tests/all.sh --changed "$base" 2>&1)
check "...and the last line counts it, not its directory" "$(grep -qxF '3 of 4 suites passed (narrowed: a + 1 suite elsewhere + tests)' <<<"$out"; echo $?)"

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

exit $fail
