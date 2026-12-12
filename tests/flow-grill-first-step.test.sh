#!/usr/bin/env bash
# all.sh: prose-check
# #2450: the flow's grill always loads domain-modeling. The flow names
# `/grill-with-docs` as its first step, and `grill-me`, a local edit to an
# upstream skill that a sync could undo, loads both skills.
#
# Blind to: whether a model makes both Skill calls.
set -uo pipefail
root=$(git rev-parse --show-toplevel) || exit 1
fail=0
for f in flow/RULES.md flow/claude/WORKFLOW.md grill-me/SKILL.md; do
  [ -s "$root/$f" ] || { echo "FAIL: $f missing or empty"; exit 1; }
done
for f in flow/RULES.md flow/claude/WORKFLOW.md; do
  if grep -q 'grill-me' "$root/$f"; then echo "FAIL: $f still names grill-me"; fail=1; fi
  grep -qF '`/grill-with-docs`' "$root/$f" || { echo "FAIL: $f does not name /grill-with-docs"; fail=1; }
done
for s in grilling domain-modeling; do
  grep -F 'Call the Skill tool' "$root/grill-me/SKILL.md" | grep -qF "\"$s\"" ||
    { echo "FAIL: grill-me/SKILL.md does not call the Skill tool for $s"; fail=1; }
done
[ "$fail" = 0 ] || exit 1
echo "ok: the flow's grill loads domain-modeling"
