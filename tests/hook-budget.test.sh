#!/usr/bin/env bash
# #2434: the JS/TS pre-commit hook runs no test and no build, both setup skills
# state the hook's seconds budget, and the merge gate setup-pre-commit tells a
# repo to declare is one `selector_check.py` can read, so the tests moved out of
# the hook still run somewhere.
# all.sh: prose-check (reads setup-pre-commit and setup-python-repo)
#
# Blind to: whether a model follows the prose or times the hook.
set -uo pipefail
root=$(git rev-parse --show-toplevel) || exit 1
js="$root/setup-pre-commit/SKILL.md"
py="$root/setup-python-repo/SKILL.md"
for f in "$js" "$py"; do [ -s "$f" ] || { echo "FAIL: $f missing or empty"; exit 1; }; done

block() { # <file> <heading regex>: the first fenced block under that heading
  awk -v h="$2" '$0 ~ h {on=1; next} on && /^ *```/ {if (in_f) exit; in_f=1; next} in_f' "$1"
}
hook=$(block "$js" '^### .*Create `[.]husky/pre-commit`')
want=$'npx lint-staged\nnpm run typecheck'
[ "$hook" = "$want" ] || { printf 'FAIL: the husky hook is not lint-staged + typecheck:\n%s\n' "$hook"; exit 1; }

budget='**Hook budget: 10 seconds.**'
for f in "$js" "$py"; do
  grep -qF "$budget" "$f" || { echo "FAIL: $f does not state '$budget'"; exit 1; }
done

tmp=$(mktemp -d) || exit 1
trap 'rm -rf "$tmp"' EXIT
block "$js" '^### .*Declare the merge gate' >"$tmp/AGENTS.md"
got=$(python3 "$root/implement/selector_check.py" command --root "$tmp" 2>&1) ||
  { echo "FAIL: the declared merge gate does not parse: $got"; exit 1; }
want='npm run typecheck && npm run test && npm run build'
[ "$got" = "$want" ] || { echo "FAIL: merge gate is '$got', want '$want'"; exit 1; }
echo "ok: the hook holds no test or build, and the merge gate runs both"
