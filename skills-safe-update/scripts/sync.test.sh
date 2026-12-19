#!/usr/bin/env bash
# `safe-update.sh sync <skill>` end to end (#2547): one skill merged on a ticket
# branch with the new upstream hash recorded in the branch, and the live lock
# moved only once the record is on the default branch. A local git repo stands
# in for github through fake_gh.py. No network, no real npx.
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT="$here/safe-update.sh"
. "$here/../../tests/fixture-identity.sh"
WORK=$(mktemp -d); trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/home" "$WORK/tmp" "$WORK/bin"
unset SKILL_LOCK   # the lock must resolve from the fixture checkout
export CLAUDE_SKILLS_DIR="$WORK/claude-skills"
export HOME="$WORK/home" TMPDIR="$WORK/tmp" GIT_CONFIG_GLOBAL=/dev/null
export GIT_CONFIG_NOSYSTEM=1
fixture_env

fails=0
ok(){ printf 'ok   %s\n' "$1"; }
bad(){ printf 'FAIL %s\n' "$1"; fails=$((fails + 1)); }
check(){ if [ "$2" = "$3" ]; then ok "$1"; else bad "$1 — expected [$2] got [$3]"; fi; }
has(){ case $2 in *"$3"*) ok "$1" ;; *) bad "$1 — missing [$3] in: $2" ;; esac; }

printf '#!/usr/bin/env bash\nexec python3 "%s/fake_gh.py" "$@"\n' "$here" > "$WORK/bin/gh"
printf '#!/usr/bin/env bash\nexit 0\n' > "$WORK/bin/npx"
chmod +x "$WORK/bin/gh" "$WORK/bin/npx"
export PATH="$WORK/bin:$PATH" FAKE_UPSTREAM="$WORK/up"

seq_lines(){ for i in $(seq 1 10); do echo "line$i"; done; }
git init -q "$WORK/up"
mkdir -p "$WORK/up/skills/foo"; seq_lines > "$WORK/up/skills/foo/SKILL.md"
git -C "$WORK/up" add -A; git -C "$WORK/up" commit -qm v1
OLD=$(git -C "$WORK/up" rev-parse HEAD:skills/foo)

# the primary checkout holds v1 plus a local edit; the lock sits beside it
P="$WORK/home/.agents/skills"; LOCK="$WORK/home/.agents/.skill-lock.json"
mkdir -p "$P/foo"; git init -q -b trunk "$P"
cp "$WORK/up/skills/foo/SKILL.md" "$P/foo/SKILL.md"
git -C "$P" add -A; git -C "$P" commit -qm installed
sed -i 's/^line1$/line1 LOCAL/' "$P/foo/SKILL.md"
printf '{"version":3,"skills":{"foo":{"sourceUrl":"https://github.com/acme/repo","skillPath":"skills/foo/SKILL.md","skillFolderHash":"%s"}}}' "$OLD" > "$LOCK"
git -C "$P" commit -qam "local edit"
git -C "$P" symbolic-ref refs/remotes/origin/HEAD refs/remotes/origin/trunk
LOCK_BEFORE=$(cat "$LOCK")

sed -i 's/^line10$/line10 UPSTREAM/' "$WORK/up/skills/foo/SKILL.md"
echo new > "$WORK/up/skills/foo/new.md"
git -C "$WORK/up" add -A; git -C "$WORK/up" commit -qm v2
NEW=$(git -C "$WORK/up" rev-parse HEAD:skills/foo)

run(){ OUT=$(SKILLS_DIR=$1 bash "$SCRIPT" "${@:2}" 2>&1); RC=$?; }

run "$P" sync foo
check "sync on the default branch is refused" 1 "$RC"
has "refusal names the branch" "$OUT" "default branch"
run "$P" record foo "$NEW"
check "record on the default branch is refused" 1 "$RC"
check "a refused record writes nothing" "" "$(git -C "$P" status --porcelain)"

W="$P/.claude/worktrees/t"
git -C "$P" worktree add -q -b ticket "$W"
echo dirt > "$W/dirt"; run "$W" sync foo
check "sync over an uncommitted change is refused" 1 "$RC"
has "refusal names the uncommitted change" "$OUT" "uncommitted"
rm "$W/dirt"

run "$W" sync nope
check "sync of an untracked skill is refused" 1 "$RC"
has "refusal names the skill" "$OUT" "nope is not tracked"

run "$W" sync foo
check "sync exits 0" 0 "$RC"
has "local edit kept" "$(cat "$W/foo/SKILL.md")" "line1 LOCAL"
has "upstream edit merged" "$(cat "$W/foo/SKILL.md")" "line10 UPSTREAM"
check "new upstream file lands" new "$(cat "$W/foo/new.md" 2>/dev/null)"
check "branch is left committed" "" "$(git -C "$W" status --porcelain)"
has "record names the new hash" "$(cat "$W/.skill-sync.json")" "$NEW"
check "live lock is not moved by the sync" "$LOCK_BEFORE" "$(cat "$LOCK")"

run "$W"
check "an update on the ticket branch exits 0" 0 "$RC"
check "an update on the ticket branch does not move the lock" "$LOCK_BEFORE" "$(cat "$LOCK")"

run "$W" sync foo
check "a second sync exits 0" 0 "$RC"
has "a second sync says there is nothing to do" "$OUT" "already at upstream"

run "$P"
check "update before the branch lands exits 0" 0 "$RC"
check "live lock still not moved before landing" "$LOCK_BEFORE" "$(cat "$LOCK")"

git -C "$P" merge -q --squash ticket >/dev/null 2>&1; git -C "$P" commit -qm landed
git -C "$P" worktree remove "$W"; git -C "$P" branch -qD ticket
git -C "$P" reflog expire --expire=now --all; git -C "$P" gc -q --prune=now
FAKE_UPSTREAM="$WORK/gone" run "$P"
check "update after landing exits 0" 0 "$RC"
has "live lock moved to the new hash" "$(cat "$LOCK")" "$NEW"
check "the landed record is consumed" "" "$(git -C "$P" ls-files .skill-sync.json)"
check "the new base survives the squash and gc" tree "$(git -C "$P" cat-file -t "$NEW" 2>&1)"

echo "$fails failure(s)"
[ "$fails" -eq 0 ]
