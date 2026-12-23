# Sourced by backup-sync.test.sh and backup-sync-gates.test.sh, with $here set:
# a scratch directory, the script's own suite list, and scratch_repo.
# shellcheck shell=bash disable=SC2034,SC2154
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT

# The script's own list and commit subject, so neither is typed twice.
eval "$(sed -n '/^declare -A SUITES=(/,/^)/p' "$here/backup-sync.sh")"
subject=$(sed -n 's/^SUBJECT="\(.*\)"$/\1/p' "$here/backup-sync.sh")
listed=$(printf '%s\n' "${SUITES[@]}" | tr -s ' \n' '\n' | grep . | sort -u)
mkdir -p "$tmp/stub-bin"; printf '#!/bin/sh\nexit 0\n' > "$tmp/stub-bin/uv"; chmod +x "$tmp/stub-bin/uv"
PATH="$tmp/stub-bin:$PATH"

# A scratch repo: backup-sync.sh's own dir doubles as the git repo `--commit`
# operates on ($here inside the script), so each case gets its own git-init'd
# copy rather than ever touching this real checkout.
scratch_repo() { # scratch_repo <dir> -> writes a patched backup-sync.sh + fixtures, git-inits it
  local dir="$1"
  mkdir -p "$dir/claude" "$dir/vscode" "$dir/fake-vscode" "$dir/agy"
  printf '{"agy":"repo"}\n' > "$dir/agy/settings.json"
  printf '{"env":{}}\n' > "$dir/claude/settings.json"
  printf '{"vscode":true}\n' > "$dir/vscode/settings.json"
  # The real live path is a pre-existing file the glob matches; a glob over a
  # not-yet-created path matches nothing, so the redirected fake live file
  # has to already exist too, or every case below silently skips it. Starts
  # identical to the repo copy (already "synced") so a case that only cares
  # about claude/settings.json doesn't pick up a spurious vscode commit too.
  printf '{"vscode":true}\n' > "$dir/fake-vscode/settings.json"
  # Redirect the one entry whose live path is absolute and machine-real.
  sed 's#/mnt/c/Users/\*/AppData/Roaming/Code/User/settings.json#'"$dir"'/fake-vscode/settings.json#' \
    "$here/backup-sync.sh" > "$dir/backup-sync.sh"
  chmod +x "$dir/backup-sync.sh"
  cp "$here/settings-hook-drops.sh" "$here/settings-env-names.sh" "$dir/"
  git -C "$dir" init -q
  . "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/../tests/fixture-identity.sh"
  fixture_identity "$dir" "$tmp" || exit 2
  # Every suite the script lists exists here and passes; a case that wants a
  # red one rewrites it. A .py suite runs under uv, so uv is a stub too.
  local suite
  for suite in $listed; do
    mkdir -p "$(dirname "$dir/$suite")"; printf 'exit 0\n' > "$dir/$suite"
  done
  git -C "$dir" add -A
  # The subject --commit writes: it is what marks these repo copies as backed up.
  git -C "$dir" commit -q -m "$subject"
}

# `--commit` as the hook runs it, then the background run it started (#3204).
# Prints what the hook would show plus every refusal that run saved, so a case
# reads the outcome without caring that it came a run later. The next --commit
# is what prints a saved refusal, and a case of its own covers that.
wait_run() { # wait_run <dir>: until the background run, if any, is over
  [ -e "$1/.git/backup-sync/lock" ] && flock "$1/.git/backup-sync/lock" true
  return 0
}
commit_wait() { # commit_wait <dir> [--commit-arg...]
  local d=$1 out rc
  out=$(bash "$d/backup-sync.sh" --commit 2>&1); rc=$?
  wait_run "$d"
  cat "$d/.git/backup-sync/refused/"* 2>/dev/null
  printf '%s' "$out"
  return $rc
}
