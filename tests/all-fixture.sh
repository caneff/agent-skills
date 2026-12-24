# shellcheck shell=bash
# Sourced by the two suites of tests/all.sh, changed.test.sh and runner.test.sh:
# a shadow repo of fake suites, so no case reads this repo, and the helpers that
# build it and judge a run. Sets $root, $shadow and $fail, and fresh() sets $base
# (the commit before a case's change); has() and has_pass() read the caller's $out.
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
  cp "$root/tests/all.sh" "$root/tests/suite-edges.py" "$root/tests/edge_sources.py" "$root/tests/comment_only.py" "$shadow/repo/tests/"
  . "$root/tests/seam-env-files.sh" && copy_seam_env_files "$root" "$shadow/repo" || exit 1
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
