#!/usr/bin/env bash
# One fixture per discovery rule in a shadow repo, so a renamed or retired real
# suite cannot fail it.
set -uo pipefail
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES
root=$(git rev-parse --show-toplevel) || exit 1
shadow=$(mktemp -d) || { echo "FAIL: mktemp -d"; exit 1; }
trap 'rm -rf "$shadow"' EXIT

repo="$shadow/repo"
mkdir -p "$repo/tests" "$repo/s" "$repo/p" "$repo/cargo" "$repo/flow/mods/m" "$repo/skillplug" "$repo/testedplug"
. "$root/tests/seam-env-files.sh" && copy_seam_files "$root" "$repo" || exit 1
echo 'exit 0' >"$repo/s/one.test.sh"
echo 'def test_x(): pass' >"$repo/p/two_test.py"
printf '[package]\nname = "x"\n' >"$repo/cargo/Cargo.toml"
for plug in flow/mods/m skillplug testedplug; do
  mkdir -p "$repo/$plug/.claude-plugin"; echo '{}' >"$repo/$plug/.claude-plugin/plugin.json"
done
echo 'test' >"$repo/testedplug/x.test.ts"
git -C "$repo" init -q
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/fixture-identity.sh"
fixture_identity "$repo" "$shadow" || exit 2
git -C "$repo" add -A
git -C "$repo" commit -qm base

listed=$(cd "$repo" && bash tests/all.sh --list) || { echo "FAIL: all.sh --list exited non-zero"; exit 1; }

fail=0
for label in s/one.test.sh p/two_test.py cargo/Cargo.toml flow/mods/m testedplug; do
  grep -qxF "$label" <<<"$listed" || { echo "FAIL: $label not discovered"; fail=1; }
done

! grep -qxF "skillplug" <<<"$listed" || { echo "FAIL: skillplug (no test.ts) was discovered"; fail=1; }

(cd "$repo" && bash tests/all.sh --bogus) >/dev/null 2>&1; [ $? = 2 ] || { echo "FAIL: unknown flag did not exit 2"; fail=1; }

[ "$fail" = 0 ] || { echo "--- discovered ---"; printf '%s\n' "$listed"; exit 1; }
echo "ok"
