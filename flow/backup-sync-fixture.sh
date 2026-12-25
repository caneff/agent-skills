# Sourced by backup-sync.test.sh and backup-sync-gates.test.sh, with $here set.
# shellcheck shell=bash disable=SC2034,SC2154
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT

eval "$(sed -n '/^declare -A SUITES=(/,/^)/p' "$here/backup-sync.sh")"
subject=$(sed -n 's/^SUBJECT="\(.*\)"$/\1/p' "$here/backup-sync.sh")
listed=$(printf '%s\n' "${SUITES[@]}" | tr -s ' \n' '\n' | grep . | sort -u)
mkdir -p "$tmp/stub-bin"; printf '#!/bin/sh\nexit 0\n' > "$tmp/stub-bin/uv"; chmod +x "$tmp/stub-bin/uv"
PATH="$tmp/stub-bin:$PATH"

# backup-sync.sh treats its own directory as the git repo `--commit` works on, so each
# case gets a git-init'd copy and never touches this checkout.
scratch_repo() {
  local dir="$1"
  mkdir -p "$dir/claude" "$dir/vscode" "$dir/fake-vscode" "$dir/agy"
  printf '{"agy":"repo"}\n' > "$dir/agy/settings.json"
  printf '{"env":{}}\n' > "$dir/claude/settings.json"
  printf '{"vscode":true}\n' > "$dir/vscode/settings.json"
  # A glob over a path that does not exist matches nothing, so the fake live file must
  # already exist or every case silently skips it. It starts identical to the repo copy, so
  # a case about claude/settings.json picks up no spurious vscode commit.
  printf '{"vscode":true}\n' > "$dir/fake-vscode/settings.json"
  sed 's#/mnt/c/Users/\*/AppData/Roaming/Code/User/settings.json#'"$dir"'/fake-vscode/settings.json#' \
    "$here/backup-sync.sh" > "$dir/backup-sync.sh"
  chmod +x "$dir/backup-sync.sh"
  cp "$here/settings-hook-drops.sh" "$here/settings-env-names.sh" "$dir/"
  git -C "$dir" init -q
  . "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/../tests/fixture-identity.sh"
  fixture_identity "$dir" "$tmp" || exit 2
  local suite
  for suite in $listed; do
    mkdir -p "$(dirname "$dir/$suite")"; printf 'exit 0\n' > "$dir/$suite"
  done
  git -C "$dir" add -A
  # The subject --commit writes: it is what marks these repo copies as backed up.
  git -C "$dir" commit -q -m "$subject"
}

wait_run() {
  [ -e "$1/.git/backup-sync/lock" ] && flock "$1/.git/backup-sync/lock" true
  return 0
}
# `--commit` as the hook runs it, then its run. Prints the hook's output plus every refusal
# that run saved, which the hook itself would print only on the next --commit.
commit_wait() {
  local d=$1 out rc
  out=$(bash "$d/backup-sync.sh" --commit 2>&1); rc=$?
  wait_run "$d"
  cat "$d/.git/backup-sync/refused/"* 2>/dev/null
  printf '%s' "$out"
  return $rc
}
