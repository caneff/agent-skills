#!/usr/bin/env bash
# Shared by install.sh and merge-cleanup's rebuild step. cargo install replaces
# a binary only once its build succeeds, so a failure leaves the installed one
# in place. Each successful run records the sha it installed from at
# ~/.local/state/lane/build-sha, so merge-cleanup has a baseline even after a
# run by hand. The test-only lane-fake is never named here.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
crate="$here/lane"

names=()
for n in implement-dispatch merge-cleanup; do
  grep -qx "name = \"$n\"" "$crate/Cargo.toml" && names+=(--bin "$n")
done
[ "${#names[@]}" -gt 0 ] || { echo "flow/lane-install.sh: no lane binaries found in $crate/Cargo.toml" >&2; exit 1; }

cargo install --path "$crate" --root "$HOME/.local" --force "${names[@]}"

# The record is bookkeeping: the binaries are in place by here, so nothing
# below may fail the install, not an unresolvable HEAD (no commits) and not an
# unwritable ~/.local/state. `git rev-parse HEAD` echoes the literal "HEAD" on
# stdout when it fails, so the sha goes into a variable first: a redirect
# straight to the file records "HEAD" as the baseline. With no record
# merge-cleanup rebuilds, so dropping it is the safe miss.
state_dir="$HOME/.local/state/lane"
record_build_sha() {
  local build_sha
  build_sha=$(git -C "$here/.." rev-parse HEAD 2>/dev/null) || return 1
  mkdir -p "$state_dir" || return 1
  printf '%s\n' "$build_sha" > "$state_dir/build-sha"
}
if ! record_build_sha; then
  rm -f "$state_dir/build-sha" 2>/dev/null || :
  echo "flow/lane-install.sh: no build sha recorded; merge-cleanup will rebuild" >&2
fi
