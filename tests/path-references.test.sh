#!/usr/bin/env bash
# Ensures Markdown path references and relative links resolve, and that each
# documented exclusion (docs/agents/path-references.md) holds.
# all.sh: prose-check (reads the tree's Markdown: a Markdown-only change in a directory with no suites runs it)
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

# check <relative path> <content>: a throwaway git repo holding a
# `docs/real.md` target, and the one file under test.
check() {
  local dir path content
  path=$1
  content=$2
  dir=$(mktemp -d)
  mkdir -p "$dir/docs" "$dir/$(dirname "$path")"
  : >"$dir/docs/real.md"
  printf '%s\n' "$content" >"$dir/$path"
  git -C "$dir" init -q
  git -C "$dir" add -A
  PATH_REFERENCES_ROOT="$dir" python3 tests/check-path-references.py 2>&1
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

valid live-path-and-link x.md 'See `docs/real.md:3` and [it](docs/real.md#top) and `docs/`.'
valid relative-to-source docs/a.md 'See `real.md` is bare, but `docs/real.md` and [it](real.md).'

invalid dead-path 'x.md:1: dead path `docs/gone.md`' x.md 'See `docs/gone.md`.'
invalid dead-link 'x.md:1: dead link (docs/gone.md)' x.md 'See [it](docs/gone.md).'
invalid dead-link-relative-to-source 'docs/a.md:1: dead link (docs/real.md)' docs/a.md '[it](docs/real.md)'

# One per exclusion: each line names a path that would fail if it were read.
valid ex-home 'x.md' 'See `~/docs/gone.md` and `/home/me/docs/gone.md`.'
valid ex-other-repo x.md 'See `other-repo/docs/gone.md` and `origin/main`.'
valid ex-glob x.md 'See `docs/*.md`, `docs/gone-?.md`, `docs/{a,b}.md`.'
valid ex-placeholder x.md 'See `docs/<name>.md` and `<repo>/docs/gone.md`.'
valid ex-dot-slash x.md 'See `./docs/gone.md` and `../docs/gone.md`.'
valid ex-link-in-span x.md 'Write `[it](docs/gone.md)` like so.'
valid ex-link-in-fence x.md $'```\n[it](docs/gone.md) `docs/gone.md`\n```'
valid ex-url-link x.md '[a](https://x.test/docs/gone.md) [b](#top) [c](mailto:a@b.c)'
valid ex-research-source docs/research/note.md 'Dated: `docs/gone.md` and [it](docs/gone.md).'
valid ex-adr-source docs/adr/0001-x.md 'Dated: `docs/gone.md`.'
valid ex-friction-log-source docs/agents/friction-log.md 'Dated: `docs/gone.md`.'
valid ex-fixtures-source tests/fixtures/x/y.md 'Dated: `docs/gone.md`.'
valid ex-untracked-tree x.md 'Build lands in `dist/out.js` and `node_modules/x/y.js`.'

# A reference INTO an exempt tree still resolves.
invalid into-research-dead 'x.md:1: dead path `docs/research/gone.md`' x.md 'See `docs/research/gone.md`.'

# The repo itself last, so a fixture assertion is the first thing to fail.
python3 tests/check-path-references.py

echo "ok"
