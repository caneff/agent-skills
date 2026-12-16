#!/usr/bin/env bash
# all.sh: prose-check
# #2450: the flow's grill always loads domain-modeling. #2900: the flow names
# what runs, `/grilling` + `/domain-modeling`, never the wrapper skill nothing
# invokes. `grill-me`, a local edit to an upstream skill that a sync could
# undo, loads both skills.
#
# Blind to: whether a model makes both Skill calls.
set -uo pipefail
root=$(git rev-parse --show-toplevel) || exit 1
fail=0
for f in flow/RULES.md flow/claude/WORKFLOW.md grill-me/SKILL.md; do
  [ -s "$root/$f" ] || { echo "FAIL: $f missing or empty"; exit 1; }
done
grep -qF '`/grilling` + `/domain-modeling` → `/to-spec`' "$root/flow/RULES.md" ||
  { echo "FAIL: flow/RULES.md work order does not start with /grilling + /domain-modeling"; fail=1; }
for f in flow/RULES.md flow/claude/WORKFLOW.md; do
  if grep -q 'grill-me' "$root/$f"; then echo "FAIL: $f still names grill-me"; fail=1; fi
  for s in grilling domain-modeling; do
    grep -qF "\`/$s\`" "$root/$f" || { echo "FAIL: $f does not name /$s"; fail=1; }
  done
done
# Split so this file does not match the search it runs. The two reports list
# the files a past run read; the skill and the lock file are vendored.
old='/grill-with''-docs'
git -C "$root" grep -nF "$old" -- . ':!grill-with-docs' ':!.skill-lock.json' \
  ':!docs/research/2026-12-07-fresh-eyes-walk-to-spec.md' \
  ':!docs/research/2026-12-07-fresh-eyes-walk-triage.md'
case $? in
  0) echo "FAIL: the lines above still name $old"; fail=1 ;;
  1) ;;
  *) echo "FAIL: git grep did not run"; fail=1 ;;
esac
for s in grilling domain-modeling; do
  grep -F 'Call the Skill tool' "$root/grill-me/SKILL.md" | grep -qF "\"$s\"" ||
    { echo "FAIL: grill-me/SKILL.md does not call the Skill tool for $s"; fail=1; }
done
[ "$fail" = 0 ] || exit 1
echo "ok: the flow's grill loads domain-modeling"
