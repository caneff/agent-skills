#!/usr/bin/env bash
# A caller's leaked GIT_* must not let this repo's suite touch that caller's repo
# (the incident of 2026-09-07). The leak is pointed at a separate victim repo.
# The "N suites passed" line is the check that catches a missing scrub: without
# it all.sh resolves its root against the victim, finds no suites and reports 0.
#
# A nested tests/all.sh would discover a nested copy of this file, so it no-ops
# on a sentinel value minted here; a stray variable of that name fails loudly.
#
# The shadow gets tests/all.sh but never .git: this checkout may be a linked
# worktree whose .git is a pointer file.
set -uo pipefail

_nested_sentinel="git-env-scrub-nested-pass"

if [ "${GIT_ENV_SCRUB_TEST_ACTIVE:-}" = "$_nested_sentinel" ]; then
  echo "SKIP (nested pass)"
  exit 0
fi
if [ -n "${GIT_ENV_SCRUB_TEST_ACTIVE:-}" ]; then
  echo "FAIL: GIT_ENV_SCRUB_TEST_ACTIVE is already set in the environment to an unexpected value; a stray leak must not be read as a nested SKIP/PASS"
  exit 1
fi

unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES
root="$(git rev-parse --show-toplevel)"

shadow=$(mktemp -d)
victim=$(mktemp -d)
trap 'rm -rf "$shadow" "$victim"' EXIT

mkdir -p "$shadow/tests"
cp "$root/tests/all.sh" "$shadow/tests/all.sh" \
  || { echo "FAIL: could not copy tests/all.sh into the shadow"; exit 1; }
# The probe writes through git: with the leak live it would land in the victim.
cat >"$shadow/probe.test.sh" <<'PROBE'
#!/usr/bin/env bash
git config --local probe.ran yes
[ -z "${BASH_ENV:-}" ] || git config --local probe.bash-env leaked
[ -z "${SEAM_ENV_PROBE:-}" ] || git config --local probe.settings-env leaked
git update-index --add --cacheinfo "100644,$(git hash-object -w --stdin </dev/null),probe-marker"
PROBE
mkdir -p "$shadow/flow/claude"
cp "$root/flow/settings-env-names.sh" "$shadow/flow/settings-env-names.sh" \
  || { echo "FAIL: could not copy flow/settings-env-names.sh into the shadow"; exit 1; }
echo '{"env":{"SEAM_ENV_PROBE":"1"}}' >"$shadow/flow/claude/settings.json"
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/fixture-identity.sh"
git -C "$shadow" init -q \
  || { echo "FAIL: could not init the shadow repo"; exit 1; }
git -C "$shadow" add -A \
  && { fixture_identity "$shadow" "${TMPDIR:-/tmp}" && git -C "$shadow" commit -q -m shadow; } \
  || { echo "FAIL: could not commit the shadow"; exit 1; }

git init -q "$victim" \
  || { echo "FAIL: could not init the victim repo"; exit 1; }
before_config=$(cat "$victim/.git/config")
before_ls=$(cd "$victim" && ls -A; find .git -type f | sort)

out=$(
  cd "$shadow" &&
    GIT_ENV_SCRUB_TEST_ACTIVE="$_nested_sentinel" \
    GIT_DIR="$victim/.git" GIT_WORK_TREE="$victim" GIT_INDEX_FILE="$victim/.git/index" \
    BASH_ENV=/dev/null SEAM_ENV_PROBE=1 \
    bash "$shadow/tests/all.sh" 2>&1
)
rc=$?

if [ "$rc" != 0 ]; then
  echo "FAIL: nested tests/all.sh exited $rc under a leaked GIT_DIR"
  printf '%s\n' "$out"
  exit 1
fi
if ! printf '%s\n' "$out" | grep -qE '^[1-9][0-9]* suites passed$'; then
  echo "FAIL: nested tests/all.sh reported no suites run — it must have resolved its root against the leaked/victim repo instead of the shadow working tree"
  printf '%s\n' "$out"
  exit 1
fi

if [ "$(git -C "$shadow" config --local --get probe.ran)" != yes ]; then
  echo "FAIL: the probe suite did not write into the shadow repo, so the run did not resolve its root there"
  exit 1
fi

if [ -n "$(git -C "$shadow" config --local --get probe.bash-env)" ]; then
  echo "FAIL: BASH_ENV reached a suite through tests/all.sh"
  exit 1
fi

if [ -n "$(git -C "$shadow" config --local --get probe.settings-env)" ]; then
  echo "FAIL: a variable named in the settings.json env block reached a suite through tests/all.sh"
  exit 1
fi

for broken in '{' '{"hooks":{}}' '{"env":[]}'; do
  printf '%s\n' "$broken" >"$shadow/flow/claude/settings.json"
  bout=$(cd "$shadow" && GIT_ENV_SCRUB_TEST_ACTIVE="$_nested_sentinel" bash tests/all.sh 2>&1); brc=$?
  if [ "$brc" = 0 ] || printf '%s\n' "$bout" | grep -qE '^[0-9]+ suites passed$'; then
    echo "FAIL: tests/all.sh ran suites (rc=$brc) with an unreadable env block: $broken"
    exit 1
  fi
done

after_config=$(cat "$victim/.git/config")
after_ls=$(cd "$victim" && ls -A; find .git -type f | sort)
if [ "$before_config" != "$after_config" ] || [ "$before_ls" != "$after_ls" ]; then
  echo "FAIL: the leaked GIT_DIR let the suite rewrite or write into the victim repo it pointed at"
  exit 1
fi
echo "ALL PASS"
