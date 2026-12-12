#!/usr/bin/env bash
# all.sh: prose-check
# #2453: prune-domain-docs is a hand-run grill. It stays off model inference
# and loads both skills it is built from.
#
# Blind to: whether a model makes both Skill calls, or prunes well.
set -uo pipefail
root=$(git rev-parse --show-toplevel) || exit 1
f="$root/prune-domain-docs/SKILL.md"
[ -s "$f" ] || { echo "FAIL: prune-domain-docs/SKILL.md missing or empty"; exit 1; }
fail=0
awk '/^---$/{n++; next} n==1' "$f" | grep -qx 'disable-model-invocation: true' ||
  { echo "FAIL: frontmatter does not set disable-model-invocation: true"; fail=1; }
for s in grilling domain-modeling; do
  grep -F 'Call the Skill tool' "$f" | grep -qF "\"$s\"" ||
    { echo "FAIL: no Skill tool call for $s"; fail=1; }
done
[ "$fail" = 0 ] || exit 1
echo "ok: prune-domain-docs is hand-run and loads grilling and domain-modeling"
