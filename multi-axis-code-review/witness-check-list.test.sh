#!/usr/bin/env bash
# `witness-check.sh --list` and `--dispose` (#2866): one call runs a worker's whole mutation
# pass through the single-mutation form, and one call records every green's disposition.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/witness-check-testlib.sh"

list="$scratch/list.json"
ll="$scratch/list-ledger.jsonl"
KL=(--repo skills --ticket 3 --ledger "$ll")
call() { # <args...>: the list forms take no --worktree of their own, so call the script as-is
  ( cd "$repo" && HOME="$home" PATH="$scratch/bin:$PATH" bash "$checker" "$@" 2>&1 )
}

cat >"$list" <<'JSON'
[{"id": "r1", "file": "m1.py", "old": "assert 1 == 1", "new": "assert 1 == 2"},
 {"id": "g1", "file": "m2.py", "old": "assert 1 == 1", "new": "assert 1 == 1 or 0", "test": "echo ok"},
 {"id": "bad", "file": "dup.py", "old": "x = 1", "new": "x = 2"},
 {"id": "r2", "file": "lit.txt", "old": "old line", "new": "new line", "test": "cat lit.txt; grep -q 'old line' lit.txt"}]
JSON
rc=0; out="$(call --list "$list" --worktree "$repo" --test 'python3 m1.py && echo ran || { echo assertion failed; exit 1; }' --worker "${KL[@]}")" || rc=$?
check "a refused mutation (exit 2) is not the list's exit status: got $rc
$out" [ "$rc" -eq 2 ]
check "the outcomes are not counted by id:
$out" grep -qxF 'mutations: 2 red (r1, r2); 1 green (g1); 1 not run (bad)' <<<"$out"
check "the green's row id is not named:
$out" grep -qxF 'green row: skills/3/worker-mutation/1/g1' <<<"$out"
for want in "r1|worker-mutation red" "g1|worker-mutation green" "r2|worker-mutation red"; do
  check "row ${want%%|*} is '$(row_field "$ll" "${want%%|*}" type outcome)', wanted '${want#*|}'" \
    [ "$(row_field "$ll" "${want%%|*}" type outcome)" = "${want#*|}" ]
done
check "the refused mutation wrote a row" [ "$(row_field "$ll" bad type)" = MISSING ]
check "a list run left worktrees registered" [ "$(trees)" -eq 2 ]

dispositions="$scratch/dispositions.json"
printf '[{"id": "g1", "disposition": "accepted", "reason": "why"}]' >"$dispositions"
rc=0; out="$(call --dispose "$dispositions" "${KL[@]}")" || rc=$?
check "the disposition was not recorded (exit $rc):
$out" grep -qxF 'disposition g1: recorded' <<<"$out"
check "no disposition row for g1 in the ledger" grep -q '"accepted"' "$ll"
# A red has nothing to dispose: the ledger's refusal is the call's exit status.
printf '[{"id": "r1", "disposition": "accepted", "reason": "why"}]' >"$dispositions"
rc=0; out="$(call --dispose "$dispositions" "${KL[@]}")" || rc=$?
check "disposing a red did not fail (exit $rc):
$out" [ "$rc" -ne 0 ]
check "the refusal is not named:
$out" grep -q 'disposition r1: REFUSED' <<<"$out"

# The list is checked whole before anything runs.
refused() { # <description> <json>
  printf '%s' "$2" >"$list"
  local rc=0 out
  out="$(call --list "$list" --worktree "$repo" --test 'echo x' --no-ledger)" || rc=$?
  check "$1: not refused (exit $rc): $out" [ "$rc" -eq 2 ]
  check "$1: a mutation ran anyway: $out" bash -c '! grep -q "per-mutant limit" <<<"$0"' "$out"
}
ok='{"id": "a", "file": "m1.py", "old": "1 == 1", "new": "1 == 2"}'
refused "a repeated id" "[$ok, $ok]"
refused "a mistyped key" "[$ok, {\"id\": \"b\", \"fiel\": \"m1.py\"}]"
refused "an empty list" "[]"
refused "no list at all" "not json"
refused "a number for a string" "[$ok, {\"id\": \"b\", \"old\": 1}]"

finish multi-axis-code-review/witness-check-list.test.sh
