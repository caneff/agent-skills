#!/usr/bin/env bash
# Contract test for fast-forward-primary.sh: a real push from a linked
# worktree, then the PostToolUse JSON for it on stdin. The primary checkout is
# read back with git, so a hook that printed "fast-forwarded" and moved
# nothing fails here.
# Run: bash flow/claude/hooks/fast-forward-primary.test.sh
set -uo pipefail
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
hook="$here/fast-forward-primary.sh"
# shellcheck source=../../../tests/fixture-identity.sh
. "$here/../../../tests/fixture-identity.sh"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export HOME="$tmp/home" XDG_CONFIG_HOME="$tmp/config" GIT_CONFIG_GLOBAL="$tmp/gitconfig" GIT_CONFIG_NOSYSTEM=1
mkdir -p "$HOME"
fixture_env

fails=0
pass() { echo "PASS: $1"; }
fail() { echo "FAIL: $1"; fails=1; }

# A fresh world: bare origin, a primary clone on main, a linked worktree on
# branch `work`. Sets $primary and $wt.
fresh() {
  rm -rf "$tmp/w"; mkdir -p "$tmp/w"
  git init -q --bare -b main "$tmp/w/origin.git"
  git clone -q "$tmp/w/origin.git" "$tmp/w/primary" 2>/dev/null
  primary="$tmp/w/primary"
  git -C "$primary" checkout -q -b main 2>/dev/null
  echo one > "$primary/f"; git -C "$primary" add f; git -C "$primary" commit -qm one
  git -C "$primary" push -q origin main
  git -C "$primary" remote set-head origin main
  wt="$tmp/w/wt"
  git -C "$primary" worktree add -q -b work "$wt"
  echo two > "$wt/g"; git -C "$wt" add g; git -C "$wt" commit -qm two
}

# event <cwd> <command> [response-json]: the PostToolUse JSON.
event() {
  local resp=${3-'{"stdout":"","stderr":"To origin\n   a..b  HEAD -> main\n","interrupted":false}'}
  jq -n --arg cwd "$1" --arg cmd "$2" --argjson r "$resp" \
    '{hook_event_name:"PostToolUse",tool_name:"Bash",cwd:$cwd,tool_input:{command:$cmd},tool_response:$r}'
}
# context: the additionalContext the hook printed, "" for silence.
ctx() { jq -r '.hookSpecificOutput.additionalContext // empty' 2>/dev/null; }
behind() { git -C "$primary" fetch -q origin; git -C "$primary" rev-list --count HEAD..origin/main; }

# --- push to main from the worktree fast-forwards a clean primary on main
fresh
git -C "$wt" push -q origin HEAD:main 2>/dev/null
out=$(event "$wt" "git push origin HEAD:main" | bash "$hook"); rc=$?
[ "$rc" = 0 ] && pass "exit 0" || fail "exit $rc"
[ "$(git -C "$primary" rev-parse HEAD)" = "$(git -C "$wt" rev-parse HEAD)" ] \
  && pass "clean primary on main fast-forwarded to the pushed commit" || fail "primary did not move"
grep -q fast-forwarded <<<"$(ctx <<<"$out")" && pass "it says it fast-forwarded" || fail "no fast-forward line: $out"

# --- dirty primary
fresh
git -C "$wt" push -q origin HEAD:main 2>/dev/null
echo dirt >> "$primary/f"
before=$(git -C "$primary" rev-parse HEAD)
out=$(event "$wt" "git push origin HEAD:main" | bash "$hook")
[ "$(git -C "$primary" rev-parse HEAD)" = "$before" ] && pass "dirty primary untouched" || fail "dirty primary moved"
[ "$(cat "$primary/f")" = "$(printf 'one\ndirt')" ] && pass "dirty edit kept" || fail "dirty edit lost"
grep -q "skipped: .*dirty" <<<"$(ctx <<<"$out")" && pass "dirty skip line" || fail "dirty line: $out"

# --- primary on another branch
fresh
git -C "$wt" push -q origin HEAD:main 2>/dev/null
git -C "$primary" checkout -q -b other
before=$(git -C "$primary" rev-parse main)
out=$(event "$wt" "git push origin HEAD:main" | bash "$hook")
[ "$(git -C "$primary" rev-parse main)" = "$before" ] && [ "$(git -C "$primary" branch --show-current)" = other ] \
  && pass "primary on another branch untouched" || fail "primary on another branch changed"
grep -q "skipped: .*on branch other" <<<"$(ctx <<<"$out")" && pass "other-branch skip line" || fail "other-branch line: $out"

# --- push to a non-default branch
fresh
git -C "$wt" push -q origin HEAD:feature 2>/dev/null
before=$(git -C "$primary" rev-parse HEAD)
out=$(event "$wt" "git push origin HEAD:feature" | bash "$hook")
[ "$(git -C "$primary" rev-parse HEAD)" = "$before" ] && pass "non-default push leaves primary" || fail "non-default push moved primary"
grep -q "skipped: .*feature.*not the default branch" <<<"$(ctx <<<"$out")" && pass "non-default skip line" || fail "non-default line: $out"

# --- a bare `git push` resolves its target from the upstream
fresh
git -C "$wt" push -q -u origin HEAD:main 2>/dev/null
git -C "$wt" branch -q --set-upstream-to=origin/main work
out=$(event "$wt" "git push" | bash "$hook")
[ "$(git -C "$primary" rev-parse HEAD)" = "$(git -C "$wt" rev-parse HEAD)" ] \
  && pass "bare push to the upstream main fast-forwards" || fail "bare push: $out"

# --- primary diverged: not a fast-forward
fresh
echo local > "$primary/h"; git -C "$primary" add h; git -C "$primary" commit -qm local
git -C "$wt" push -q origin HEAD:main 2>/dev/null
before=$(git -C "$primary" rev-parse HEAD)
out=$(event "$wt" "git push origin HEAD:main" | bash "$hook")
[ "$(git -C "$primary" rev-parse HEAD)" = "$before" ] && pass "diverged primary untouched" || fail "diverged primary moved"
grep -q "skipped: .*not a fast-forward" <<<"$(ctx <<<"$out")" && pass "diverged skip line" || fail "diverged line: $out"

# --- unparseable pushes say so and touch nothing
fresh
git -C "$wt" push -q origin HEAD:main 2>/dev/null
before=$(git -C "$primary" rev-parse HEAD)
for c in 'git push origin "$(echo HEAD:main)"' 'git push --all origin' 'git -C /x push origin main'; do
  out=$(event "$wt" "$c" | bash "$hook")
  grep -q "could not parse" <<<"$(ctx <<<"$out")" && pass "unparseable says so: $c" || fail "unparseable '$c': $out"
done
[ "$(git -C "$primary" rev-parse HEAD)" = "$before" ] && pass "unparseable leaves primary" || fail "unparseable moved primary"

# --- a result it cannot read, and one that was rejected
out=$(event "$wt" "git push origin HEAD:main" 'null' | bash "$hook")
grep -q "could not read" <<<"$(ctx <<<"$out")" && pass "missing response says so" || fail "missing response: $out"
[ "$(git -C "$primary" rev-parse HEAD)" = "$before" ] && pass "missing response leaves primary" || fail "missing response moved primary"
out=$(event "$wt" "git push origin HEAD:main" '{"stdout":"","stderr":" ! [rejected]        HEAD -> main (non-fast-forward)\nerror: failed to push some refs\n"}' | bash "$hook")
grep -q "did not land" <<<"$(ctx <<<"$out")" && pass "rejected push says so" || fail "rejected: $out"

# --- not a push: silence
out=$(event "$wt" "git log --grep push origin" | bash "$hook")
[ -z "$out" ] && pass "non-push is silent" || fail "non-push printed: $out"
out=$(event "$wt" "echo git push origin main" | bash "$hook")
[ -z "$out" ] && pass "a push only mentioned is silent" || fail "mention printed: $out"

[ "$fails" = 0 ] && echo "ALL PASS" || { echo "FAILURES"; exit 1; }
