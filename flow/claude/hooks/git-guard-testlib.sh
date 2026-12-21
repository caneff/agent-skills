# shellcheck shell=bash
# Sourced by block-dangerous-git.test.sh and the git-guard-*.test.sh suites,
# never run: the throwaway repo, the `gh` stub and the `run` helper.
set -uo pipefail
# A caller's leaked GIT_DIR/GIT_WORK_TREE/GIT_INDEX_FILE/GIT_COMMON_DIR/
# GIT_OBJECT_DIRECTORY/GIT_ALTERNATE_OBJECT_DIRECTORIES would redirect the
# repo init below at that caller's repo instead of $tmp (#620).
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
hook="$here/block-dangerous-git.sh"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export XDG_CACHE_HOME="$tmp/cache"   # keep the ownership cache out of the real one
# The hook reads pushRemote, pushDefault and insteadOf, which git also takes
# from the global and system config: point both at this test's own files.
mkdir -p "$tmp/home"
export HOME="$tmp/home" XDG_CONFIG_HOME="$tmp/config" GIT_CONFIG_GLOBAL="$tmp/gitconfig" GIT_CONFIG_NOSYSTEM=1
printf '[user]\n\tname = test\n\temail = test@example.invalid\n' > "$GIT_CONFIG_GLOBAL"

# A throwaway repo with a github origin, sitting on its default branch.
repo="$tmp/repo"
git init -q -b main "$repo"
git -C "$repo" remote add origin https://github.com/caneff/agent-skills.git

# gh stub: `gh api user` prints $STUB_LOGIN, `gh repo view` prints $STUB_OWNER/name.
# Either being empty makes the stub exit non-zero, standing in for "gh broke".
# With $STUB_REPOS naming a file, `gh repo view <url> ... -q <filter>` answers
# per repo instead: each line is `<owner/name> <owner login> <isFork> <parent
# owner/name or ->`, the filter runs over that repo's JSON, a repo not listed
# is GitHub's "Could not resolve", and an empty $STUB_LOGIN fails every call.
stubdir="$tmp/bin"
mkdir -p "$stubdir"
cat > "$stubdir/gh" <<'STUB'
#!/usr/bin/env bash
if [ -n "${STUB_REPOS:-}" ] && [ "$1 $2" = "repo view" ]; then
  [ -n "${STUB_LOGIN:-}" ] || { echo "${STUB_ERR:-}" >&2; exit 1; }
  slug=${3#*github.com}; slug=${slug#[:/]}; slug=${slug%/}; slug=${slug%.git}
  filter=.; prev=
  for a in "$@"; do [ "$prev" = -q ] && filter=$a; prev=$a; done
  line=$(awk -v s="$slug" 'tolower($1) == tolower(s)' "$STUB_REPOS")
  [ -n "$line" ] || { echo "GraphQL: Could not resolve to a Repository with the name '$slug'. (repository)" >&2; exit 1; }
  read -r name owner fork parent <<< "$line"
  jq -rn --arg n "${name#*/}" --arg o "$owner" --argjson f "$fork" --arg p "$parent" \
    '{name: $n, owner: {login: $o}, isFork: $f,
      parent: (if $p == "-" then null else {owner: {login: ($p | split("/")[0])}, name: ($p | split("/")[1])} end)}' \
    | jq -r "$filter"
  exit
fi
case "$1 $2" in
  "api user")  [ -n "${STUB_LOGIN:-}" ] || { echo "${STUB_ERR:-}" >&2; exit 1; }; printf '%s\n' "$STUB_LOGIN" ;;
  "repo view") [ -n "${STUB_OWNER:-}" ] || { echo "${STUB_ERR:-}" >&2; exit 1; }; printf '%s/agent-skills\n' "$STUB_OWNER" ;;
  *) exit 1 ;;
esac
STUB
chmod +x "$stubdir/gh"

fails=0
# run <name> <expected-exit> <command-string> [<substring stderr must contain>]
# RUN_CWD picks the directory (default $repo); RUN_FORBID is a substring stderr must not hold.
run() {
  local name=$1 want=$2 cmd=$3 needle=${4:-}
  local out rc
  out=$(printf '%s' "$cmd" | jq -Rs '{tool_name:"Bash",tool_input:{command:.}}' \
        | (cd "${RUN_CWD:-$repo}" && PATH="$stubdir:$PATH" bash "$hook") 2>&1)
  rc=$?
  if [ "$rc" != "$want" ]; then
    echo "FAIL: $name — want exit $want, got $rc"; echo "  out: $out"; fails=1; return
  fi
  if [ -n "$needle" ] && [[ "$out" != *"$needle"* ]]; then
    echo "FAIL: $name — stderr missing '$needle'"; echo "  out: $out"; fails=1; return
  fi
  if [ -n "${RUN_FORBID:-}" ] && [[ "$out" == *"$RUN_FORBID"* ]]; then
    echo "FAIL: $name — stderr holds '$RUN_FORBID'"; echo "  out: $out"; fails=1; return
  fi
  echo "PASS: $name"
}

# copy_hooks <dir>: the hook and every lib it sources, for the cases that run a
# copy of the guard from another tree.
copy_hooks() {
  cp "$hook" "$here/command-scan-lib.sh" "$here"/git-guard-*-lib.sh \
    "$here/git-guard-read.py" "$here/git_guard_walk.py" "$here"/footgun_*.py "$1/"
}

# run_without_reader <run args...>: `run` against a copy of the guard that has
# no git-guard-read.py.
run_without_reader() {
  rm -rf "$tmp/noreader"; mkdir -p "$tmp/noreader"
  copy_hooks "$tmp/noreader"
  rm -f "$tmp/noreader/git-guard-read.py"
  local hook="$tmp/noreader/block-dangerous-git.sh"
  run "$@"
}

# An owned fork checkout ($fork), an owned non-fork ($solo) and the repo table
# the gh stub answers from; STUB_REPOS and STUB_LOGIN are exported for them.
make_fork_fixtures() {
fork="$tmp/fork"
git init -q -b master "$fork"
git -C "$fork" remote add origin https://github.com/caneff/penpa-edit.git
git -C "$fork" remote add upstream https://github.com/swaroopg92/penpa-edit.git
solo="$tmp/solo"
git init -q -b main "$solo"
git -C "$solo" remote add origin git@github.com:caneff/solo.git
cat > "$tmp/repos" <<'EOF'
caneff/penpa-edit caneff true swaroopg92/penpa-edit
swaroopg92/penpa-edit swaroopg92 false -
caneff/solo caneff false -
someone-else/fork someone-else true caneff/solo
EOF
export STUB_REPOS="$tmp/repos" STUB_LOGIN=caneff
}

# A disposable worktree under .scratch/ and a worker's worktree, both linked to
# $repo, which needs a commit first.
make_scratch_and_worker_worktrees() {
  mkdir -p "$repo/.scratch" "$repo/.claude/worktrees"
  git -C "$repo" worktree add -q --detach "$repo/.scratch/mutation-m1"
  git -C "$repo" worktree add -q --detach "$repo/.claude/worktrees/implement-9"
}

finish() {
  [ "$fails" = 0 ] && echo "ALL PASS" || { echo "FAILURES"; exit 1; }
}
