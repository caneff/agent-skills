#!/usr/bin/env bash
set -uo pipefail
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES CARGO_TARGET_DIR LANE_CARGO_WAIT
root=$(git rev-parse --show-toplevel) || exit 1
w="$root/tests/lane-cargo.sh"
shadow=$(mktemp -d) || { echo "FAIL: mktemp -d"; exit 1; }
trap 'rm -rf "$shadow"' EXIT
fail=0
no() { echo "FAIL: $*"; fail=1; }
xdg="$shadow/xdg"; shared="$xdg/agent-skills/cargo-target"
export XDG_CACHE_HOME="$xdg" CARGO_HOME="${CARGO_HOME:-$HOME/.cargo}" RUSTUP_HOME="${RUSTUP_HOME:-$HOME/.rustup}"

mkcrate() { # <dir> <printed word>: a crate named lane that prints the word
  mkdir -p "$1/src"
  printf '[package]\nname = "lane"\nversion = "0.1.0"\nedition = "2021"\n' >"$1/Cargo.toml"
  printf 'fn main() { println!("%s"); }\n' "$2" >"$1/src/main.rs"
}

mkcrate "$shadow/a" A
got=$(bash "$w" "$shadow/a/Cargo.toml" -- bash -c 'printf %s "$CARGO_TARGET_DIR"')
[ "$got" = "$shared" ] || no "default target dir was '$got', wanted '$shared'"

got=$(CARGO_TARGET_DIR="$shadow/mine" bash "$w" "$shadow/a/Cargo.toml" -- bash -c 'printf %s "$CARGO_TARGET_DIR"')
[ "$got" = "$shadow/mine" ] || no "caller's CARGO_TARGET_DIR overridden: '$got'"

# B's source is older than A's build, so cargo would call it fresh.
mkcrate "$shadow/b" B
touch -d '2001-01-01' "$shadow/b/src/main.rs" "$shadow/b/Cargo.toml"
a_out=$(bash "$w" "$shadow/a/Cargo.toml" -- cargo run -q --manifest-path "$shadow/a/Cargo.toml" 2>&1)
b_out=$(bash "$w" "$shadow/b/Cargo.toml" -- cargo run -q --manifest-path "$shadow/b/Cargo.toml" 2>&1)
[ "$a_out" = A ] || no "checkout A ran '$a_out'"
[ "$b_out" = B ] || no "checkout B ran '$b_out' (another checkout's build)"

mkdir -p "$xdg/agent-skills"
( exec 8>"$xdg/agent-skills/cargo-target.lock"; flock 8; sleep 20 ) & holder=$!
for _ in $(seq 100); do flock -n "$xdg/agent-skills/cargo-target.lock" true || break; sleep 0.1; done # poll-fallthrough: the next line fails when the holder never took the lock
flock -n "$xdg/agent-skills/cargo-target.lock" true && no "the background holder never took the lock"
got=$(LANE_CARGO_WAIT=1 bash "$w" "$shadow/a/Cargo.toml" -- bash -c 'printf %s "$CARGO_TARGET_DIR"; exit 7' 2>/dev/null); rc=$?
kill "$holder" 2>/dev/null; wait "$holder" 2>/dev/null
case "$got" in "$xdg/agent-skills/cargo-target-private."*) ;; *) no "busy lock did not fall back to a private dir: '$got'" ;; esac
[ "$rc" = 7 ] || no "the command's exit status was lost (rc=$rc)"
[ ! -e "$got" ] || no "the private dir $got was left behind"

mkdir -p "$shadow/bad"; printf 'not toml' >"$shadow/bad/Cargo.toml"
out=$(bash "$w" "$shadow/bad/Cargo.toml" -- bash -c 'echo RAN' 2>/dev/null); rc=$?
{ [ "$rc" != 0 ] && [ "$out" != RAN ]; } || no "a manifest cargo cannot read still ran the command (rc=$rc)"

bash "$w" "$shadow/a/Cargo.toml" -- bash -c 'exit 3'; [ $? = 3 ] || no "locked path lost the exit status"

repo="$shadow/repo"; mkdir -p "$repo/tests" "$repo/c/src"
cp "$w" "$repo/tests/"
. "$root/tests/seam-env-files.sh" && copy_seam_files "$root" "$repo" || exit 1
printf '[package]\nname = "c"\nversion = "0.1.0"\nedition = "2021"\n' >"$repo/c/Cargo.toml"
printf '#[test]\nfn t() { assert!(std::env::var("CARGO_TARGET_DIR").unwrap().ends_with("agent-skills/cargo-target")); }\n' >"$repo/c/src/lib.rs"
git -C "$repo" init -q
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/fixture-identity.sh"
fixture_identity "$repo" "$shadow" || exit 2
git -C "$repo" add -A; git -C "$repo" commit -qm base
(cd "$repo" && bash tests/all.sh) >"$shadow/run.out" 2>&1 || { no "fixture cargo suite failed"; cat "$shadow/run.out"; }

# The install suite re-runs itself inside the wrapper; running it is minutes of
# cargo, so this reads the call site rather than executing it.
grep -q 'exec bash "\$root/tests/lane-cargo.sh"' "$root/flow/install.test.sh" || no "flow/install.test.sh does not go through tests/lane-cargo.sh"

[ "$fail" = 0 ] || exit 1
echo ok
