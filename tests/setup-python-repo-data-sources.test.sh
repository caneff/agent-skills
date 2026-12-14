#!/usr/bin/env bash
# #2438: the AGENTS.md template carries a `## Data sources` slot (logs, running
# page, database, tracker, a command each), filled by
# setup-python-repo/SKILL.md § 7.
# all.sh: prose-check (reads setup-python-repo)
#
# Blind to: whether a model fills the slot with commands that work.
set -uo pipefail
root=$(git rev-parse --show-toplevel) || exit 1
t="$root/setup-python-repo/templates/AGENTS.md"
s="$root/setup-python-repo/SKILL.md"
for f in "$t" "$s"; do [ -s "$f" ] || { echo "FAIL: $f missing or empty"; exit 1; }; done

section() { awk -v h="$2" 'index($0, h) == 1 {on=1; next} on && /^## / {exit} on' "$1"; }
slot=$(section "$t" '## Data sources')
[ -n "$slot" ] || { echo "FAIL: template has no '## Data sources' section"; exit 1; }
for source in Logs 'Running page' Database Tracker; do
  grep -qE "^- $source: \`[^\`]+\`" <<<"$slot" ||
    { echo "FAIL: template Data sources has no '$source' line with a command"; exit 1; }
done
step=$(section "$s" '## 7. Docs + task runner')
grep -qF '## Data sources' <<<"$step" || { echo "FAIL: SKILL.md § 7 does not fill '## Data sources'"; exit 1; }
echo "ok: the Data sources slot is in the template and § 7 fills it"
