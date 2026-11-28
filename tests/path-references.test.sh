#!/usr/bin/env bash
# Ensures Markdown path references and relative links resolve, and that each
# documented exclusion (docs/agents/path-references.md) holds.
# all.sh: prose-check (reads the tree's Markdown: a Markdown-only change in a directory with no suites runs it)
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

. tests/fixture-identity.sh

# check <relative path> <content>: a throwaway git repo holding a committed
# `docs/real.md` target and the one file under test. `$setup`, when set, names
# a function run on the repo first (history, ignored trees). The temp
# directory is removed whatever the outcome.
check() {
  local base dir rc
  base=$(mktemp -d) || return 2
  dir=$base/repo
  if mkdir -p "$dir/docs" "$dir/$(dirname "$1")" \
    && : >"$dir/docs/real.md" \
    && git -C "$dir" init -q \
    && fixture_identity "$dir" "$base" \
    && "${setup:-:}" "$dir" \
    && printf '%s\n' "$2" >"$dir/$1" \
    && git -C "$dir" add -A \
    && git -C "$dir" commit -qm case; then
    PATH_REFERENCES_ROOT="$dir" python3 tests/check-path-references.py 2>&1
    rc=$?
  else
    echo "could not build the fixture repo"
    rc=2
  fi
  rm -rf "$base"
  return $rc
}

# A top-level skill directory, committed and then deleted.
retired_skill() {
  mkdir "$1/gone-skill" \
    && : >"$1/gone-skill/SKILL.md" \
    && git -C "$1" add -A \
    && git -C "$1" commit -qm add \
    && git -C "$1" rm -rq gone-skill \
    && git -C "$1" commit -qm retire
}

# A `dist/` tree on disk, ignored, so git tracks none of it.
ignored_dist() {
  mkdir "$1/dist" && : >"$1/dist/out.js" && echo 'dist/' >"$1/.gitignore"
}

# A `dist/` tree git tracks, without the file the case names.
tracked_dist() {
  mkdir "$1/dist" && : >"$1/dist/keep.js"
}

# A tracked name git quotes in its default output (non-ASCII bytes).
accented_name() {
  : >"$1/docs/café.md"
}

valid() {
  local name=$1
  shift
  if ! output=$(check "$@"); then
    echo "FAIL: valid case $name was rejected: $output"
    exit 1
  fi
}

invalid() {
  local name=$1 want=$2
  shift 2
  if output=$(check "$@"); then
    echo "FAIL: checker accepted $name"
    exit 1
  fi
  if ! grep -qF -- "$want" <<<"$output"; then
    echo "FAIL: $name failed for another reason: $output"
    exit 1
  fi
}

# excluded <name> <path> <content> <twin content> <want>: <content> holds only
# references the exclusion drops, so it passes; <twin content>, in the same
# file, is the form the exclusion does not cover and fails on <want>. The twin
# shows the file is read, so the green is the exclusion's (defect class 3).
excluded() {
  valid "$1" "$2" "$3"
  invalid "$1 (twin)" "$5" "$2" "$4"
}

valid live-path-and-link x.md 'See `docs/real.md:3` and [it](docs/real.md#top) and `docs/`.'
setup=accented_name valid quoted-name x.md 'See `docs/café.md` and [it](docs/café.md).'
valid relative-to-source docs/a.md 'See `real.md` is bare, but `docs/real.md` and [it](real.md).'

invalid dead-path 'x.md:1: dead path `docs/gone.md`' x.md 'See `docs/gone.md`.'
invalid dead-link 'x.md:1: dead link (docs/gone.md)' x.md 'See [it](docs/gone.md).'
invalid dead-link-relative-to-source 'docs/a.md:1: dead link (docs/real.md)' docs/a.md '[it](docs/real.md)'
invalid dead-link-dot-slash 'docs/a.md:1: dead link (./gone.md)' docs/a.md '[it](./gone.md)'

# A path into a top-level directory the history once held is read: a retired
# skill's references go red. The same span with no such history is another
# repo's, and is not read.
setup=retired_skill invalid deleted-top-level 'x.md:1: dead path `gone-skill/SKILL.md`' x.md 'See `gone-skill/SKILL.md`.'
valid ex-other-repo x.md 'See `gone-skill/SKILL.md` and `other-repo/docs/gone.md`.'

# One per exclusion in docs/agents/path-references.md, each with its twin.
dead='x.md:1: dead path `docs/gone.md`'
excluded ex-home docs/a.md 'See `~/docs/gone.md`.' 'See `docs/gone.md`.' 'docs/a.md:1: dead path `docs/gone.md`'
excluded ex-absolute docs/a.md 'See `/docs/gone.md`.' 'See `docs/gone.md`.' 'docs/a.md:1: dead path `docs/gone.md`'
excluded ex-no-extension x.md 'See `docs/gone` and `origin/main`.' 'See `docs/gone/`.' 'x.md:1: dead path `docs/gone/`'
excluded ex-glob-star x.md 'See `docs/*.md`.' 'See `docs/gone.md`.' "$dead"
excluded ex-glob-question x.md 'See `docs/gone-?.md`.' 'See `docs/gone.md`.' "$dead"
excluded ex-glob-bracket x.md 'See `docs/gone-[ab].md`.' 'See `docs/gone.md`.' "$dead"
excluded ex-glob-brace x.md 'See `docs/gone-{a}.md`.' 'See `docs/gone.md`.' "$dead"
excluded ex-shell-expansion x.md 'See `docs/$NAME.md` and `$HOME/docs/gone.md`.' 'See `docs/gone.md`.' "$dead"
excluded ex-placeholder x.md 'See `docs/<name>.md` and `<repo>/docs/gone.md`.' 'See `docs/gone.md`.' "$dead"
excluded ex-dot-slash docs/sub/a.md 'See `./gone.md` and `../gone.md`.' 'See `docs/gone.md`.' 'docs/sub/a.md:1: dead path `docs/gone.md`'
excluded ex-link-in-span x.md 'Write `[it](docs/gone.md)` like so.' 'Write [it](docs/gone.md) like so.' 'x.md:1: dead link (docs/gone.md)'
excluded ex-link-in-fence x.md $'```\n[it](docs/gone.md) `docs/gone.md`\n```' $'```\n```\n[it](docs/gone.md) `docs/gone.md`' 'x.md:3: dead link (docs/gone.md)'
excluded ex-url-link x.md '[a](https://x.test/docs/gone.md) [b](#top) [c](mailto:a@b.c)' '[a](docs/gone.md)' 'x.md:1: dead link (docs/gone.md)'
excluded ex-link-rooted x.md '[a](/docs/gone.md) and [b](~/docs/gone.md)' '[a](docs/gone.md)' 'x.md:1: dead link (docs/gone.md)'
# A dated record's twin is the same text in an ordinary file.
dated='Dated: `docs/gone.md` and [it](docs/gone.md).'
for source in docs/research/note.md docs/adr/0001-x.md docs/agents/friction-log.md tests/fixtures/x/y.md; do
  valid "ex-dated-source $source" "$source" "$dated"
done
invalid ex-dated-source-twin 'docs/a.md:1: dead path `docs/gone.md`' docs/a.md "$dated"
setup=ignored_dist valid ex-untracked-tree x.md 'Build lands in `dist/out.js` and `node_modules/x/y.js`.'
setup=tracked_dist invalid ex-untracked-tree-twin 'x.md:1: dead path `dist/out.js`' x.md 'Build lands in `dist/out.js`.'

# A reference INTO an exempt tree still resolves.
invalid into-research-dead 'x.md:1: dead path `docs/research/gone.md`' x.md 'See `docs/research/gone.md`.'

# The repo itself last, so a fixture assertion is the first thing to fail.
python3 tests/check-path-references.py

echo "ok"
