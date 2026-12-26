#!/usr/bin/env bash
# Type-checks every plugin that tracks TypeScript (each mod under flow/mods/ and
# exa-search-hook/) with the pinned `tsc`, `noImplicitAny` on, against the
# engine's own types, so a fake that returns the wrong shape fails here and not
# in a model's session (#3304).
#
# The engine writes those types (`.claude-plugin/types/`, git-ignored) each time
# it loads a mod from a folder, so a fresh worktree or CI has none. Each plugin
# takes its own copy, then the primary checkout's, then any mod's. Nothing is
# copied into git. With none anywhere, or no `tsc`, the suite exits 1 saying
# NOT RUN: a check that could not look must never read as a pass.
# all.sh: repo-wide (exa-search-hook/ has no suite of its own; a change there must still reach this check)
set -uo pipefail
root=$(git rev-parse --show-toplevel) || exit 1
cd "$root" || exit 1
# The primary checkout is the parent of the repo's shared git dir.
primary=$(cd "$(git rev-parse --git-common-dir)/.." && pwd)

# The pinned tsc is installed once, in the primary checkout; this suite never installs.
tsc=
for base in "$root" "$primary"; do
  [ -x "$base/node_modules/.bin/tsc" ] && { tsc=$base/node_modules/.bin/tsc; break; }
done
[ -n "$tsc" ] || { echo "NOT RUN: no node_modules/.bin/tsc in $root or $primary"; exit 1; }

# <plugin dir>: the engine's types folder for it, or nothing.
types_for() {
  local base dir
  for base in "$root" "$primary"; do
    for dir in "$base/$1" "$base"/flow/mods/*; do
      if [ -f "$dir/.claude-plugin/types/tsconfig.json" ]; then
        echo "$dir/.claude-plugin/types"
        return 0
      fi
    done
  done
  return 1
}

tmp=$(mktemp -d) || exit 1
trap 'rm -rf "$tmp"' EXIT
checked=0 failed=0
while IFS= read -r manifest; do
  dir=$(dirname "$(dirname "$manifest")")
  files=$(git ls-files -- "$dir/*.ts" "$dir/*.tsx")
  [ -n "$files" ] || continue
  types=$(types_for "$dir") || {
    echo "NOT RUN: no engine types for $dir (own, the primary checkout's, or any mod's)."
    echo "  The engine writes .claude-plugin/types/ when it loads a mod from a folder: start a Claude session with the mod loaded."
    exit 1
  }
  # The extended config carries the engine's compiler options and type roots; the
  # files are this checkout's tracked sources, and nothing else.
  printf '%s\n' "$files" | python3 -c '
import json, sys
root, types = sys.argv[1:]
files = [f"{root}/{line}" for line in sys.stdin.read().split()]
print(json.dumps({"extends": f"{types}/tsconfig.json", "compilerOptions": {"noImplicitAny": True}, "include": [], "files": files}))
' "$root" "$types" >"$tmp/tsconfig.json"
  if "$tsc" --noEmit -p "$tmp/tsconfig.json"; then
    echo "ok   $dir ($(wc -l <<<"$files" | tr -d ' ') files, types from ${types%/.claude-plugin/types})"
  else
    echo "FAIL $dir"
    failed=1
  fi
  checked=$((checked + 1))
done < <(git ls-files -- '*/.claude-plugin/plugin.json')

[ "$checked" -gt 0 ] || { echo "NOT RUN: no plugin with tracked TypeScript found"; exit 1; }
exit "$failed"
