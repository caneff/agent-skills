#!/usr/bin/env bash
# #2127: setup-python-repo no longer offers a Peacock window colour or ignores
# .vscode/ (Chris no longer uses VS Code). Fails if either file mentions
# peacock or vscode again. setup-peacock-color/ itself stays and is not read.
#
# Blind to: a mention in another file of the skill (convert.md, other
# templates); the ticket names exactly these two.
set -uo pipefail
root=$(git rev-parse --show-toplevel) || exit 1
files=("$root/setup-python-repo/SKILL.md" "$root/setup-python-repo/templates/gitignore")
for f in "${files[@]}"; do
  [ -s "$f" ] || { echo "FAIL: $f missing or empty"; exit 1; }
done
hits=$(grep -n -i 'peacock\|vscode' "${files[@]}"); rc=$?
case $rc in
  1) ;;  # no match: the only clean answer
  0) echo "FAIL: setup-python-repo still mentions peacock/vscode:"; echo "$hits"; exit 1 ;;
  *) echo "FAIL: grep exited $rc, not a clean no-match"; exit 1 ;;
esac
echo "ok: setup-python-repo has no peacock/vscode lines"
