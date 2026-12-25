# shellcheck shell=bash
# Sourced by witness-check.sh. Reads `top`, `worktree` and `with_wt`, and `witness` when
# `carry_working_tree` runs. Returns 1 when it cannot list the packages. Sets `nm_missing`,
# and defines `nm_missing_for`, `prepare` and `carry_working_tree`.
#
# The witness gets PYTHONDONTWRITEBYTECODE=1 and no `__pycache__` (why: at the export below).
# Wherever the witness has no `node_modules`, it gets a symlink to the one Node would find
# from the reviewed tree: the nearest walking up from its top, else the primary checkout's
# (the git common dir's parent), so a review run from `.claude/worktrees/` still finds it.
# Below the top, each folder at or above a `package.json` gets the reviewed tree's own, else
# the primary checkout's. A load failure is `unknown` when a `package.json` declares
# dependencies and has no `node_modules` on its path: the top one always, one below it only
# when the output or the covering command names its folder.
# The link is shared with the reviewed tree, not a copy: a workspace package it links
# back into the tree resolves to the reviewed tree's files, a tool cache written through it
# lands there, and it shows as untracked where `.gitignore` says `node_modules/`
# (docs/research/2026-10-04-witness-node-modules-symlink.md).
#
# A `uv.lock` at HEAD gets `uv sync --frozen` in each witness: its own `.venv`, never a link
# to the reviewed tree's, whose editable install would import the reviewed tree's code.
# `vendor` is not set up.

# Never write bytecode in a witness. Python trusts a .pyc whose recorded source
# mtime (to the second) and size match, so a body that runs its suite, makes a
# same-size edit and runs it again inside one second reads the first run's
# bytecode and reports HOLLOW for a test that would have gone red.
export PYTHONDONTWRITEBYTECODE=1
nm_source=""
dir="$top"
while :; do
  if [ -d "$dir/node_modules" ]; then nm_source="$dir/node_modules"; break; fi
  [ "$dir" != / ] || break
  dir=$(dirname "$dir")
done
primary=""
if common=$(git -C "$worktree" rev-parse --path-format=absolute --git-common-dir 2>/dev/null); then
  primary=$(dirname "$common")
fi
if [ -z "$nm_source" ] && [ -n "$primary" ] && [ -d "$primary/node_modules" ]; then
  nm_source="$primary/node_modules"
fi
nm_missing=0
if [ -z "$nm_source" ] && git -C "$worktree" cat-file -e HEAD:package.json 2>/dev/null &&
   git -C "$worktree" show HEAD:package.json | grep -Eq '"(dependencies|devDependencies)"'; then
  nm_missing=1
  echo "witness check: package.json declares dependencies but no node_modules was found from $top or the primary checkout - a mutation that cannot load a module reads unknown" >&2
fi
# `nm_nested`: the `node_modules` below the top, by folder. `nm_unmet`: the folders whose package
# declares dependencies and has none on its path. The packages read are those the witness will
# hold: HEAD's, or the working tree's under `--with-working-tree`.
declare -A nm_nested=()
nm_unmet=()
if [ "$with_wt" -eq 1 ]; then
  mapfile -d '' -t packages < <(git -C "$top" ls-files -z -co --exclude-standard -- ':(glob)**/package.json' ':!.scratch')
else
  mapfile -d '' -t packages < <(git -C "$top" ls-tree -r -z --name-only HEAD)
fi
wait "$!" || { echo "witness check: could not list the package.json files in $top" >&2; return 1; }
for package in "${packages[@]}"; do
  case "/$package" in */node_modules/*) continue ;; */package.json) ;; *) continue ;; esac
  folder=$(dirname "$package")
  [ "$folder" != . ] || continue
  found="$nm_source"
  dir="$folder"
  while [ "$dir" != . ]; do
    for base in "$top" "$primary"; do
      if [ -n "$base" ] && [ -d "$base/$dir/node_modules" ]; then
        nm_nested[$dir]="$base/$dir/node_modules"; found="$base/$dir/node_modules"; break
      fi
    done
    dir=$(dirname "$dir")
  done
  [ -z "$found" ] || continue
  if [ "$with_wt" -eq 1 ]; then cat "$top/$package" 2>/dev/null
  else git -C "$top" show "HEAD:$package"; fi | grep -Eq '"(dependencies|devDependencies)"' || continue
  nm_unmet+=( "$folder" )
  echo "witness check: $package declares dependencies but no node_modules was found for it in $top or the primary checkout - a mutation in it that cannot load a module reads unknown" >&2
done
nm_missing_for() { # <output file> <covering command> -> 1 when a load failure there is no red
  local dir
  for dir in "${nm_unmet[@]}"; do
    if grep -qF "/$dir/" "$1" 2>/dev/null || [[ " $2 " == *[[:space:]/]"$dir"[[:space:]/\;\&]* ]]; then
      echo 1; return
    fi
  done
  echo "$nm_missing"
}
link_modules() {
  [ -d "$1" ] && [ ! -e "$1/node_modules" ] && [ ! -L "$1/node_modules" ] || return 0
  ln -s "$2" "$1/node_modules" || {
    echo "witness check: could not link node_modules into $1" >&2; return 1; }
}
link_all_modules() {
  local dir
  [ -z "$nm_source" ] || link_modules "$1" "$nm_source" || return 1
  for dir in "${!nm_nested[@]}"; do
    link_modules "$1/$dir" "${nm_nested[$dir]}" || return 1
  done
}
prepare() {
  find "$1" -name __pycache__ -type d -prune -exec rm -rf {} + || {
    echo "witness check: could not clear __pycache__ in $1" >&2; return 1; }
  link_all_modules "$1" || return 1
  # `--frozen` installs the lock as committed and never rewrites it, and an
  # inherited UV_PROJECT_ENVIRONMENT is dropped so the `.venv` is the witness's
  # own. A failed sync leaves the mutation unreached: `unknown`, never a pass.
  if [ -f "$1/uv.lock" ]; then
    (cd "$1" && env -u UV_PROJECT_ENVIRONMENT uv sync --frozen --quiet) || {
      echo "witness check: uv sync failed in $1" >&2; return 1; }
  fi
}
# Read from HEAD, the tree the witness is built from, so it agrees with the sync: the
# reviewer should be told a `.venv` was never set up.
git -C "$worktree" cat-file -e HEAD:uv.lock 2>/dev/null ||
  echo "witness check: no uv.lock at HEAD - .venv is left unset in the witness" >&2

# `--with-working-tree`: HEAD is already checked out, so carry the uncommitted edits over
# (deletions and renames included, binary-safe), then the untracked files that are not ignored,
# `.scratch/` excepted. A linked `node_modules` is not copied: copying it through its own link
# fails. The last link pass reaches a package folder that only the working tree has.
carry_working_tree() {
  local dir skip=( ':!.scratch' )
  [ -z "$nm_source" ] || skip+=( ':(exclude,literal)node_modules' )
  for dir in "${!nm_nested[@]}"; do skip+=( ":(exclude,literal)$dir/node_modules" ); done
  git -C "$top" diff HEAD --binary | git -C "$witness" apply || return 1
  git -C "$top" ls-files -o --exclude-standard -z -- . "${skip[@]}" |
    (cd "$top" && xargs -0 -r -I% cp --parents % "$witness/") &&
    link_all_modules "$witness"
}
