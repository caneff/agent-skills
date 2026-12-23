#!/usr/bin/env bash
# settings-env-names.sh (#3207): the names in the env block of a settings.json,
# and a stop, never an empty list, for a file it cannot read.
# Run: bash flow/settings-env-names.test.sh
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
fails=0
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT

out=$(bash "$here/settings-env-names.sh" "$here/claude/settings.json" 2>&1); rc=$?
want=$(jq -r '.env | keys[]' "$here/claude/settings.json" | sort)
if [ "$rc" = 0 ] && [ -n "$want" ] && [ "$out" = "$want" ]; then
  echo "PASS prints every name in the tree's own env block, and the default path is that file"
else
  echo "FAIL names rc=$rc out=[$out] want=[$want]"; fails=1
fi
[ "$(bash "$here/settings-env-names.sh")" = "$want" ] || { echo "FAIL the default path is not claude/settings.json"; fails=1; }

printf '{"env":{}}\n' >"$tmp/empty.json"
out=$(bash "$here/settings-env-names.sh" "$tmp/empty.json" 2>&1); rc=$?
if [ "$rc" = 0 ] && [ -z "$out" ]; then
  echo "PASS an env block that is an empty object is no names, exit 0"
else
  echo "FAIL empty env block rc=$rc out=[$out]"; fails=1
fi

printf '{not json\n' >"$tmp/broken.json"
printf '{"hooks":{}}\n' >"$tmp/noenv.json"
printf '{"env":["A"]}\n' >"$tmp/list.json"
printf '{"env":{"A B":"1"}}\n' >"$tmp/badname.json"
printf '[]\n' >"$tmp/array.json"
for f in "$tmp/missing.json" broken noenv list badname array; do
  [ -e "$f" ] || [ "$f" = "$tmp/missing.json" ] && path=$f || path="$tmp/$f.json"
  out=$(bash "$here/settings-env-names.sh" "$path" 2>&1); rc=$?
  if [ "$rc" = 1 ] && printf '%s' "$out" | grep -q '^settings-env-names: cannot read the env block'; then
    echo "PASS ${path##*/} stops with exit 1 and a message"
  else
    echo "FAIL ${path##*/} rc=$rc out=[$out]"; fails=1
  fi
done

[ "$fails" = 0 ] && echo "ALL PASS" || { echo "FAILURES"; exit 1; }
