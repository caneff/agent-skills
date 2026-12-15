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
before=$(git -C "$primary" rev-parse main); before_other=$(git -C "$primary" rev-parse other)
out=$(event "$wt" "git push origin HEAD:main" | bash "$hook")
[ "$(git -C "$primary" rev-parse main)" = "$before" ] && [ "$(git -C "$primary" rev-parse other)" = "$before_other" ] \
  && [ "$(git -C "$primary" branch --show-current)" = other ] \
  && pass "primary on another branch untouched" || fail "primary on another branch changed"
grep -q "skipped: .*on branch other" <<<"$(ctx <<<"$out")" && pass "other-branch skip line" || fail "other-branch line: $out"

# --- push to a non-default branch
fresh
git -C "$wt" push -q origin HEAD:main 2>/dev/null   # origin/main is ahead, but this push is not the event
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
for c in 'git push origin "$(echo HEAD:main)"' 'git push --all origin' 'git -C /x push origin main' 'git push origin $REF' 'git push origin `echo main`' 'git --no-pager push origin main' 'cd rel && git push origin main' 'git push origin main "x; y"'; do
  out=$(event "$wt" "$c" | bash "$hook")
  grep -q "could not parse" <<<"$(ctx <<<"$out")" && pass "unparseable says so: $c" || fail "unparseable '$c': $out"
done
[ "$(git -C "$primary" rev-parse HEAD)" = "$before" ] && pass "unparseable leaves primary" || fail "unparseable moved primary"

# --- a quoted separator never hides the push (#2639)
for c in "git commit -q -m \"Subject line

Body line; with a semicolon # and a hash.

Co-Authored-By: X\" && git push -q origin main; git status --porcelain" \
         'git commit -m "a; b" && git push origin main' \
         'git commit -m "fix #12" && git push origin main' \
         "git commit -m 'a && b' ; git push origin main" \
         'git push origin main # an unclosed " quote in a comment'; do
  fresh
  git -C "$wt" push -q origin HEAD:main 2>/dev/null
  out=$(event "$wt" "$c" | bash "$hook")
  [ "$(git -C "$primary" rev-parse HEAD)" = "$(git -C "$wt" rev-parse HEAD)" ] \
    && grep -q fast-forwarded <<<"$(ctx <<<"$out")" \
    && pass "quoted separator: primary fast-forwarded: ${c%%$'\n'*}" || fail "quoted separator '$c': $out"
done
fresh
git -C "$wt" push -q origin HEAD:main 2>/dev/null
out=$(event "$wt" 'git push origin main && echo "oops' | bash "$hook")
grep -q "a quote is never closed" <<<"$(ctx <<<"$out")" && pass "unterminated quote skips, naming it" || fail "unterminated: $out"
out=$(event "$wt" 'git push origin main "unterminated' | bash "$hook")
grep -q "could not parse" <<<"$(ctx <<<"$out")" && pass "unterminated quote on the push itself skips" || fail "unterminated push: $out"
# a quoted separator, newline-split commands, a mid-word # and an escaped quote each leave exactly the pushes written
one() { # <command> <label>: one note, a fast-forward, nothing about another branch
  fresh; git -C "$wt" push -q origin HEAD:main 2>/dev/null
  out=$(event "$wt" "$1" | bash "$hook")
  [ "$(git -C "$primary" rev-parse HEAD)" = "$(git -C "$wt" rev-parse HEAD)" ] \
    && grep -q fast-forwarded <<<"$out" && ! grep -q "not the default branch" <<<"$out" \
    && pass "$2" || fail "$2: $out"
}
one 'git commit -m "x && git push origin feature"; git push origin main' "a push inside double quotes is not a second push"
one $'echo hi\ngit push origin main' "a newline separates commands"
one 'git commit -m "say \"hi; there\"" && git push origin main' "an escaped quote does not end the string"
fresh; git -C "$wt" push -q origin HEAD:main 2>/dev/null
out=$(event "$wt" 'git push origin main && echo a#b ; git push origin feature' | bash "$hook")
[ "$(grep -o 'fast-forwarded\|not the default branch' <<<"$out" | wc -l)" = 2 ] && pass "a # inside a word is not a comment" || fail "mid-word #: $out"
# the hook cannot split without awk: a push still hears about it
noawk="$tmp/noawk"; mkdir -p "$noawk"
for t in dirname readlink cat sed jq; do ln -sf "$(command -v $t)" "$noawk/$t"; done
out=$(event "$wt" "git push origin HEAD:main" | PATH="$noawk" /bin/bash "$hook")
grep -q "could not run (awk is not on PATH)" <<<"$out" && pass "missing awk is named" || fail "no awk: $out"
badawk="$tmp/badawk"; mkdir -p "$badawk"
for t in dirname readlink cat sed jq; do ln -sf "$(command -v $t)" "$badawk/$t"; done
printf '#!/bin/sh\nexit 1\n' > "$badawk/awk"; chmod +x "$badawk/awk"
out=$(event "$wt" "git push origin HEAD:main" | PATH="$badawk" /bin/bash "$hook")
grep -q "could not run (the command could not be split)" <<<"$out" && pass "a failing awk is named" || fail "failing awk: $out"
out=$(event "$wt" 'git commit -m "m; n" && git push origin "$(echo main)"' | bash "$hook")
grep -q "an argument expands or redirects" <<<"$(ctx <<<"$out")" && pass "expanding arg after a quoted separator still refused" || fail "expanding arg: $out"
fresh
git -C "$wt" push -q origin HEAD:main 2>/dev/null
before=$(git -C "$primary" rev-parse HEAD)

# --- a result it cannot read, and one that was rejected
out=$(event "$wt" "git push origin HEAD:main" 'null' | bash "$hook")
grep -q "could not read" <<<"$(ctx <<<"$out")" && pass "missing response says so" || fail "missing response: $out"
[ "$(git -C "$primary" rev-parse HEAD)" = "$before" ] && pass "missing response leaves primary" || fail "missing response moved primary"
out=$(event "$wt" "git push origin HEAD:main" '{"stdout":"","stderr":" ! [rejected]        HEAD -> main (non-fast-forward)\nerror: failed to push some refs\n"}' | bash "$hook")
grep -q "did not land" <<<"$(ctx <<<"$out")" && pass "rejected push says so" || fail "rejected: $out"

# --- push forms the session really writes
fresh
git -C "$wt" push -q origin HEAD:main 2>/dev/null
out=$(event "$wt" "git -C $wt push origin HEAD:main 2>&1 | tail -3" | bash "$hook")
[ "$(git -C "$primary" rev-parse HEAD)" = "$(git -C "$wt" rev-parse HEAD)" ] \
  && pass "git -C and a piped 2>&1 fast-forward" || fail "git -C / pipe: $out"

# a leading cd decides the repo, not the event's cwd (another repo, a second world)
fresh; primary_a=$primary
git -C "$wt" push -q origin HEAD:main 2>/dev/null
other_world="$tmp/w2"; rm -rf "$other_world"; mkdir -p "$other_world"
git init -q --bare -b main "$other_world/origin.git"; git clone -q "$other_world/origin.git" "$other_world/primary" 2>/dev/null
git -C "$other_world/primary" checkout -q -b main 2>/dev/null
echo b > "$other_world/primary/b"; git -C "$other_world/primary" add b; git -C "$other_world/primary" commit -qm b
git -C "$other_world/primary" push -q origin main; git -C "$other_world/primary" remote set-head origin main
git -C "$other_world/primary" worktree add -q -b work "$other_world/wt"
echo c > "$other_world/wt/c"; git -C "$other_world/wt" add c; git -C "$other_world/wt" commit -qm c
git -C "$other_world/wt" push -q origin HEAD:main 2>/dev/null
before_a=$(git -C "$primary_a" rev-parse HEAD)
out=$(event "$primary_a" "cd $other_world/wt && git push origin HEAD:main" | bash "$hook")
[ "$(git -C "$other_world/primary" rev-parse HEAD)" = "$(git -C "$other_world/wt" rev-parse HEAD)" ] \
  && [ "$(git -C "$primary_a" rev-parse HEAD)" = "$before_a" ] \
  && pass "a leading cd syncs the pushed repo, not the event's" || fail "cd: $out"

# two pushes in one command: the one to main counts, whatever order
fresh
git -C "$wt" push -q origin HEAD:main 2>/dev/null
out=$(event "$wt" "git push origin HEAD:main && git push origin HEAD:feature" | bash "$hook")
[ "$(git -C "$primary" rev-parse HEAD)" = "$(git -C "$wt" rev-parse HEAD)" ] \
  && [ "$(grep -o 'fast-forwarded\|not the default branch' <<<"$out" | wc -l)" = 2 ] \
  && pass "every push in a command is judged" || fail "two pushes: $out"

# the hook cannot run: a push still hears about it
nojq="$tmp/nojq"; mkdir -p "$nojq"
for t in dirname readlink cat sed; do ln -sf "$(command -v $t)" "$nojq/$t"; done
out=$(event "$wt" "git push origin HEAD:main" | PATH="$nojq" /bin/bash "$hook")
grep -q "could not run (jq is not on PATH)" <<<"$out" && pass "missing jq is named" || fail "no jq: $out"
nolib="$tmp/nolib"; mkdir -p "$nolib"; cp "$hook" "$nolib/hook.sh"
out=$(event "$wt" "git push origin HEAD:main" | bash "$nolib/hook.sh")
grep -q "could not run (command-scan-lib.sh is missing" <<<"$out" && pass "missing lib is named" || fail "no lib: $out"
out=$(event "$wt" "git status" | bash "$nolib/hook.sh")
[ -z "$out" ] && pass "missing lib is silent for a non-push" || fail "no lib, non-push: $out"

# --- not a push: silence
out=$(event "$wt" "git log --grep push origin" | bash "$hook")
[ -z "$out" ] && pass "non-push is silent" || fail "non-push printed: $out"
out=$(event "$wt" 'git commit -m "a; git push origin main"' | bash "$hook")
[ -z "$out" ] && pass "a push inside a quoted message is silent" || fail "quoted push printed: $out"
out=$(event "$wt" "echo git push origin main" | bash "$hook")
[ -z "$out" ] && pass "a push only mentioned is silent" || fail "mention printed: $out"

[ "$fails" = 0 ] && echo "ALL PASS" || { echo "FAILURES"; exit 1; }
