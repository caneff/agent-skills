#!/usr/bin/env bash
# Guards the witness check's interface (#939, #957, #1708): one mutation per call, given by
# flags (--id --file --old --new --test) or --patch, applied as one literal string replacement
# in a throwaway git worktree, with the ledger row it writes and the docs that show the form.
set -euo pipefail
# shellcheck source=witness-check-testlib.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/witness-check-testlib.sh"

# --- the one-shot interface: a test that catches the mutation reads red, one that misses it green ---
out="$(run "$repo" --id r1 "${break_m1[@]}" --test 'python3 m1.py' "${LA[@]}")" ||
  { echo "FAIL: a red mutation exited non-zero" >&2; echo "$out" >&2; fail=1; }
check "a catching test did not read 'r1: red' with its own AssertionError tagged r1" \
  bash -c 'grep -q "^r1: red" <<<"$1" && grep -q "r1|.*AssertionError" <<<"$1"' _ "$out"
check "the ledger row of the red mutation is not witness-mutation/red" \
  [ "$(row_field "$ledger" r1 type outcome)" = "witness-mutation red" ]
check "the row carries no known wall clock" [ "$(row_field "$ledger" r1 cost.wall_clock.status)" = known ]
out="$(run "$repo" --id g1 "${break_m1[@]}" --test 'python3 m2.py' "${LA[@]}")" || true
check "a test that misses the mutation did not read HOLLOW" grep -q '^g1: HOLLOW' <<<"$out"
check "the missed mutation's ledger row is not green" [ "$(row_field "$ledger" g1 outcome)" = green ]
# The reviewed checkout is untouched: the mutation lives in the witness only.
check "the mutation reached the reviewed tree's file" [ "$(cat "$repo/m1.py")" = 'assert 1 == 1' ]
check "the run left the reviewed tree dirty" [ -z "$(git -C "$repo" status --porcelain)" ]
check "the run staged something in the reviewed tree's index" [ -z "$(git -C "$repo" diff --cached --name-only)" ]
check "the run left throwaway worktrees registered, not the fixture's 2" [ "$(trees)" -eq 2 ]
# #1324: the witness lives under the review cache's one home and the run leaves nothing there.
out="$(run "$repo" --id loc1 "${break_m1[@]}" --test 'pwd; exit 1' "${LA[@]}")" || true
case "$out" in *"loc1| $home/.cache/agent-reviews/skills/witness."*"/worktrees/loc1"*) ;;
  *) echo "FAIL: the witness did not run under $home/.cache/agent-reviews/skills/witness.*/: $out" >&2; fail=1 ;; esac
check "the run left entries in the review cache home" \
  [ "$(find "$cache" -mindepth 1 -maxdepth 1 2>/dev/null | wc -l)" -eq 0 ]
# The covering command's own message stays paired with the id that produced it.
out="$(run "$repo" --id pair1 "${break_m1[@]}" --test 'echo MUTANT-pair1; exit 1' --no-ledger)" || true
check "the message line is not tagged with its id" grep -q 'pair1|.*MUTANT-pair1' <<<"$out"

# --- --old that does not occur exactly once is refused before anything runs, and no row is written ---
rows_in() { [ -s "$1" ] && wc -l <"$1" || echo 0; }
before_rows="$(rows_in "$ledger")"
refused() { # <why> <message needle> <checker args...>
  local why="$1" needle="$2"; shift 2
  local rc=0 o
  o="$(run "$repo" "$@")" || rc=$?
  { [ "$rc" -eq 2 ] && grep -qF -- "$needle" <<<"$o"; } ||
    { echo "FAIL: $why was not refused with exit 2 and '$needle' (exit $rc)" >&2; echo "$o" >&2; fail=1; }
  check "$why: ran something (a worktree is registered)" [ "$(trees)" -eq 2 ]
  check "$why: left something in the cache home" [ "$(find "$cache" -mindepth 1 -maxdepth 1 2>/dev/null | wc -l)" -eq 0 ]
}
refused '--old occurring zero times' 'occurs 0 times' --id z0 --file m1.py --old 'no such text' --new x --test 'exit 1' "${LA[@]}"
refused '--old occurring twice' 'occurs 2 times' --id z2 --file dup.py --old 'x = 1' --new 'x = 2' --test 'exit 1' "${LA[@]}"
refused '--old occurring twice, overlapping' 'occurs 2 times' --id z3 --file ov.txt --old 'aa' --new y --test 'exit 1' "${LA[@]}"
check "a refused --old wrote a ledger row" [ "$(rows_in "$ledger")" -eq "$before_rows" ]
refused 'an empty --old' '--old' --id e0 --file m1.py --old '' --new x --test 'exit 1' --no-ledger
refused 'an --old equal to --new' 'identical' --id eq --file m1.py --old 'assert 1 == 1' --new 'assert 1 == 1' --test 'exit 1' --no-ledger
refused 'an absolute --file' 'is outside the reviewed tree' --id ab --file /etc/hostname --old a --new b --test 'exit 1' --no-ledger
refused 'a --file that climbs out of the tree' 'is outside the reviewed tree' --id up --file ../x --old a --new b --test 'exit 1' --no-ledger
refused 'a --file not tracked at HEAD' 'not tracked at HEAD' --id nt --file nope.py --old a --new b --test 'exit 1' --no-ledger
refused 'a call with no --test' '--test' --id nt1 "${break_m1[@]}" --no-ledger
refused 'a call with no --id' '--id is required' "${break_m1[@]}" --test 'exit 1' --no-ledger
refused 'a call with no --file' '--file is missing' --id nm --old a --new b --test 'exit 1' --no-ledger
refused 'a call with no --old' '--old is missing' --id no --file m1.py --new b --test 'exit 1' --no-ledger
refused 'a call with no --new' '--new is missing' --id nn --file m1.py --old 'assert 1 == 1' --test 'exit 1' --no-ledger
refused 'an id of .' 'not usable as a mutation id' --id . "${break_m1[@]}" --test 'exit 1' --no-ledger
refused 'an id of ..' 'not usable as a mutation id' --id .. "${break_m1[@]}" --test 'exit 1' --no-ledger
refused '--worker with --call-site' 'not both' --id wc "${break_m1[@]}" --test 'exit 1' --no-ledger --worker --call-site
refused '--tokens without --worker' '--worker rows only' --id wt "${break_m1[@]}" --test 'exit 1' --no-ledger --tokens 1,2,3,4
refused 'the removed --mutate file form' 'unknown argument' --id mu --mutate /dev/null --test 'exit 1' --no-ledger
refused 'a mutation given by --patch and by --old together' 'not both' --id pb --patch /dev/null "${break_m1[@]}" --test 'exit 1' --no-ledger
refused 'two mutations in one call (a second positional id)' 'unknown argument' --id two "${break_m1[@]}" --test 'exit 1' --no-ledger -- other
refused 'an id that names a pytest nodeid' 'tests/a.py::t1' --id 'tests/a.py::t1' "${break_m1[@]}" --test 'exit 1' --no-ledger
refused "an id of '*'" 'not usable as a mutation id' --id '*' "${break_m1[@]}" --test 'exit 1' --no-ledger
refused 'ledger rows without --repo/--ticket' 'need --repo and --ticket' --id nl "${break_m1[@]}" --test 'exit 1'
refused '--no-ledger with ledger arguments' '--no-ledger with ledger arguments' --id nl2 "${break_m1[@]}" --test 'exit 1' --no-ledger --repo skills
refused 'a non-numeric --timeout' '--timeout needs a positive integer' --id t1 "${break_m1[@]}" --test 'exit 1' --no-ledger --timeout x
refused 'a non-numeric --baseline-seconds' '--baseline-seconds needs a positive integer' --id t2 "${break_m1[@]}" --test 'exit 1' --no-ledger --baseline-seconds x
refused '--timeout together with --baseline-seconds' 'not both' --id t3 "${break_m1[@]}" --test 'exit 1' --no-ledger --timeout 5 --baseline-seconds 5
refused '--slots 0' '--slots' --id s0 "${break_m1[@]}" --test 'exit 1' --no-ledger --slots 0

# --- strings with quotes, $, newlines and backslashes apply literally ---
old_lit=$'old line'
new_lit=$'a "dq" \'sq\' $HOME $(echo SUBST) `echo BT` \\n *.py\nsecond\\ line  '
out="$(run "$repo" --id lit1 --file lit.txt --old "$old_lit" --new "$new_lit" --test 'cat lit.txt; exit 1' --no-ledger)" || true
got="$(printf '%s\n' "$out" | sed -n 's/^  lit1| //p')"
check "quotes, \$, backticks, backslashes and a newline did not arrive literally; got: $got" \
  [ "$got" = "$(printf 'start\n%s\nend' "$new_lit")" ]
# An --old holding the same characters matches literally too (here: a multi-line --old).
out="$(run "$repo" --id lit2 --file lit.txt --old $'start\nold line' --new 'S' --test 'cat lit.txt; exit 1' --no-ledger)" || true
got="$(printf '%s\n' "$out" | sed -n 's/^  lit2| //p' | paste -sd'|')"
check "a multi-line --old did not match literally; got: $got" [ "$got" = 'S|end' ]
# The same characters in --old match literally too: it takes a separate path (the count at HEAD).
cat >"$scratch/mk_special.py" <<'MKPY'
open("sp.txt", "w").write("q \"a\" 'b' $HOME $(x) `y` \\n *\n")
MKPY
special_repo="$(make_repo specialrepo "python3 '$scratch/mk_special.py'")"
sp_old="$(cat "$special_repo/sp.txt")"
out="$(run "$special_repo" --id sp2 --file sp.txt --old "$sp_old" --new 'REPLACED' --test 'cat sp.txt; exit 1' --no-ledger)" || true
got="$(printf '%s\n' "$out" | sed -n 's/^  sp2| //p')"
check "an --old with quotes, \$, backticks and a backslash did not match literally; got: $got" [ "$got" = REPLACED ]
# A deletion (--new '') is a valid mutation.
out="$(run "$repo" --id lit3 --file lit.txt --old $'old line\n' --new '' --test 'cat lit.txt; exit 1' --no-ledger)" || true
got="$(printf '%s\n' "$out" | sed -n 's/^  lit3| //p' | paste -sd'|')"
check "an empty --new did not delete the text; got: $got" [ "$got" = 'start|end' ]

# --- --patch: the second way to give the one mutation (mutation-audit/witness.sh hands it over) ---
patch_repo="$(make_repo patchrepo 'printf "def f():\n    return 1\n" >mod.py
printf "import mod\nassert mod.f() == 1, \"MUTANT-mod: mod.f() no longer returns 1\"\n" >test_mod.py')"
sed 's/return 1/return 2/' "$patch_repo/mod.py" >"$scratch/mod.new"
( cd "$patch_repo" && diff -u mod.py "$scratch/mod.new" | sed '1s|.*|--- a/mod.py|; 2s|.*|+++ b/mod.py|' ) >"$scratch/breaks.patch" || true
out="$(run "$patch_repo" --id pt1 --patch "$scratch/breaks.patch" --test 'python3 test_mod.py' --no-ledger)" || true
check "a --patch mutation did not read red with its own assertion" bash -c 'grep -q "^pt1: red" <<<"$1" && grep -q "MUTANT-mod" <<<"$1"' _ "$out"
printf -- '--- a/absent.py\n+++ b/absent.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n' >"$scratch/stale.patch"
out="$(run "$patch_repo" --id pt2 --patch "$scratch/stale.patch" --test 'python3 test_mod.py' --no-ledger)" || true
check "a --patch that does not apply was not reported unknown" bash -c 'grep -q "^pt2: unknown" <<<"$1" && ! grep -q "^pt2: red" <<<"$1"' _ "$out"
check "a --patch that does not apply never ran the covering command" bash -c '! grep -q "MUTANT-mod" <<<"$1"' _ "$out"

# --- ledger rows: the type is the flag's, the outcome the covering command's own status ---
wl="$scratch/kinds.jsonl"
KA=(--repo skills --ticket 2 --ledger "$wl")
run "$repo" --id k1 "${break_m1[@]}" --test 'exit 1' "${KA[@]}" >/dev/null || true
run "$repo" --id k2 "${break_m1[@]}" --test 'echo x; exit 1' --call-site "${KA[@]}" >/dev/null || true
run "$repo" --id k3 "${break_m1[@]}" --test 'echo x; exit 1' --worker "${KA[@]}" >/dev/null || true
for want in "k2|call-site-mutation red" "k3|worker-mutation red"; do
  check "mutation ${want%%|*}'s ledger row is '$(row_field "$wl" "${want%%|*}" type outcome)', wanted '${want#*|}'" \
    [ "$(row_field "$wl" "${want%%|*}" type outcome)" = "${want#*|}" ]
done
# #2114: the row names the mutated file, the sha256 of --old, and the red's failing test.
want_sha="$(printf '%s' 'assert 1 == 1' | sha256sum | cut -d' ' -f1)"
check "k3's row target is '$(row_field "$wl" k3 target.file target.old_sha256)', wanted 'm1.py $want_sha'" \
  [ "$(row_field "$wl" k3 target.file target.old_sha256)" = "m1.py $want_sha" ]
run "$repo" --id k4 "${break_m1[@]}" --test 'echo "FAILED tests/t.py::test_x - boom"; exit 1' --worker --tokens 1,2,3,4 "${KA[@]}" >/dev/null || true
check "k4's failing test is '$(row_field "$wl" k4 failing_test.name)', wanted 'tests/t.py::test_x'" \
  [ "$(row_field "$wl" k4 failing_test.name)" = "tests/t.py::test_x" ]
check "k4's worker tokens are '$(row_field "$wl" k4 cost.tokens.output)', wanted 2" \
  [ "$(row_field "$wl" k4 cost.tokens.output)" = "2" ]
# A refused append is reported, not skipped: exit 4 and a line saying so.
corrupt="$scratch/corrupt.jsonl"; printf 'not json\n' >"$corrupt"
rc=0; out="$(run "$repo" --id ra "${break_m1[@]}" --test 'echo x; exit 1' --repo skills --ticket 1 --ledger "$corrupt")" || rc=$?
{ [ "$rc" -eq 4 ] && grep -q 'mutation row was not appended' <<<"$out"; } ||
  { echo "FAIL: a refused ledger append did not exit 4 and say so (exit $rc)" >&2; echo "$out" >&2; fail=1; }
check "the refused-append run left worktrees registered" [ "$(trees)" -eq 2 ]

# --- #1708: no doc shows the sourced `--mutate <file>` form, or a hand-rolled runner ---
# The skill, the briefs, the agent file and the scripts are the docs a reviewer or worker reads.
# Dated records under docs/research/ describe history and stay.
wd="$repo_root/multi-axis-code-review/references/witness.md"
doc_files=( "$repo_root"/multi-axis-code-review/{SKILL,references/*,briefs/*}.md
  "$repo_root"/multi-axis-code-review/{render-brief.py,witness-{check,setup,report,slots}.sh}
  "$repo_root"/implement/{SKILL,references/*,briefs/*}.md "$repo_root/implement/fanout-brief.py"
  "$repo_root/flow/claude/agents/diff-reviewer.md"
  "$repo_root/mutation-audit/witness.sh" "$repo_root"/tests/review_cache_e2e_golden/*.md )
left="$(grep -nE -e '--mutate <|--mutate "|--mutate \$|defines? `mutate`|defining `mutate`|write one file, outside the checkout|a file outside the checkout defining|worktree add --detach [^ ]*mutation' "${doc_files[@]}" 2>/dev/null | cut -c1-200 || true)"
check "a doc still shows the sourced --mutate file form:
$left" [ -z "$left" ]
for f in "$wd" "$repo_root/flow/claude/agents/diff-reviewer.md" \
         "$repo_root/multi-axis-code-review/briefs/correctness.md" "$repo_root/implement/SKILL.md" \
         "$repo_root/implement/briefs/fanout-worker.md"; do
  check "$f does not show the flag form" grep -q -e '--old' "$f"
done
# The ban is stated once, in the skill that owns the script; the other docs show the flag form.
check "witness.md does not say no other runner may be used" \
  grep -qi 'no other runner may be used' "$wd"

finish multi-axis-code-review/witness-check.test.sh
