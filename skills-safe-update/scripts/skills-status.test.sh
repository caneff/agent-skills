#!/usr/bin/env bash
# skills-status.sh must stop when `git stash create` fails: reporting against
# HEAD would say "unedited" for a working copy it never read. A git shim on
# PATH fails `stash create`; no network.
set -uo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORK=$(mktemp -d); trap 'rm -rf "$WORK"' EXIT
. "$SCRIPT_DIR/../../tests/fixture-identity.sh"
fixture_env
export SKILLS_DIR="$WORK/skills" SKILL_LOCK="$WORK/.skill-lock.json"
mkdir -p "$SKILLS_DIR/a" "$WORK/bin"
echo v1 > "$SKILLS_DIR/a/SKILL.md"
git -C "$SKILLS_DIR" init -q .; git -C "$SKILLS_DIR" add -A; git -C "$SKILLS_DIR" commit -qm s
echo '{"version":3,"skills":{}}' > "$SKILL_LOCK"
real=$(command -v git)
printf '#!/bin/sh\n[ "$1" = stash ] && { echo "stash boom" >&2; exit 1; }\nexec %s "$@"\n' "$real" > "$WORK/bin/git"
chmod +x "$WORK/bin/git"
out=$(PATH="$WORK/bin:$PATH" bash "$SCRIPT_DIR/skills-status.sh" 2>&1); rc=$?
fails=0
if [ "$rc" != 0 ] && [[ "$out" == *"stash"* ]]; then echo "ok   a failing git stash create stops the report"
else echo "FAIL a failing git stash create did not stop it: rc=$rc out=[$out]"; fails=1; fi
exit "$fails"
