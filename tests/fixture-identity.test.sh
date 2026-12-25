#!/usr/bin/env bash
# Callers only ever take the pass path, so this suite is what provokes the refusal.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
. "$here/fixture-identity.sh"
tmp=$(mktemp -d "${TMPDIR:-/tmp}/fixture-identity.XXXXXX")
outside=$(mktemp -d "${TMPDIR:-/tmp}/fixture-identity-outside.XXXXXX")
trap 'rm -rf "$tmp" "$outside"' EXIT
export HOME="$tmp/home"; mkdir -p "$HOME"
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null
fail=0
check() {
  if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1 (want '$2', got '$3')"; fail=1; fi
}

git init -q "$tmp/repo"
fixture_identity "$tmp/repo" "$tmp" 2>"$tmp/err"
check "repo under the root is accepted" 0 $?
check "accepted repo gets the fixture email" t@example.invalid "$(git -C "$tmp/repo" config user.email)"
check "accepted repo gets the fixture name" t "$(git -C "$tmp/repo" config user.name)"

git init -q "$outside/repo"
fixture_identity "$outside/repo" "$tmp" 2>"$tmp/err"
check "repo outside the root is refused" 1 $?
check "refused repo is left without an email" "" "$(git -C "$outside/repo" config --local user.email)"
grep -q "not under $tmp" "$tmp/err"; check "refusal names the root" 0 $?

before=$(git -C "$here" config --local user.email)
fixture_identity "$tmp/missing" "$tmp" 2>"$tmp/err"
check "missing repo is refused" 1 $?
check "cwd checkout's email is untouched" "$before" "$(git -C "$here" config --local user.email)"

git init -q "$outside/other"
fixture_identity "$outside/other" "" 2>"$tmp/err"
check "empty root is refused" 1 $?
fixture_identity "$outside/other" "$tmp/no-such-dir" 2>"$tmp/err"
check "missing root is refused" 1 $?
check "repo under a bad root is left without an email" "" "$(git -C "$outside/other" config --local user.email)"

( fixture_env
  [ "$GIT_AUTHOR_EMAIL" = t@example.invalid ] && [ "$GIT_COMMITTER_EMAIL" = t@example.invalid ] \
    && [ "$GIT_AUTHOR_NAME" = t ] && [ "$GIT_COMMITTER_NAME" = t ] )
check "fixture_env exports one identity for author and committer" 0 $?

exit $fail
