#!/usr/bin/env bash
set -euo pipefail
# shellcheck source=witness-check-testlib.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/witness-check-testlib.sh"

py_setup='printf "def f():\n    return 1\n" >mod.py
printf "import mod\nassert mod.f() == 1, \"MUTANT-py: mod.f() no longer returns 1\"\n" >test_mod.py'
pymut=(--file mod.py --old 'return 1' --new 'return 5')

# A same-size mutation whose mtime matches the bytecode written by an earlier suite run in the
# same witness reads that stale .pyc and passes. `touch -d` pins the mtime.
t="$(make_repo pyrepo "$py_setup")"
out="$(run "$t" --id py1 "${pymut[@]}" --no-ledger --test 'python3 -c "import mod; assert mod.f() == 5" && m=$(stat -c %Y mod.py) && sed -i "s/return 5/return 6/" mod.py && touch -d "@$m" mod.py && python3 -c "import mod; assert mod.f() == 5, \"MUTANT-py: stale bytecode\""')" || true
check "a same-size, same-mtime Python edit did not read red with its own assertion (stale bytecode?)" \
  bash -c 'grep -q "^py1: red" <<<"$1" && grep -q "py1|.*MUTANT-py" <<<"$1"' _ "$out"
t="$(make_repo pycache "$py_setup"'
python3 -c "import py_compile as p; p.compile(\"mod.py\", invalidation_mode=p.PycInvalidationMode.UNCHECKED_HASH)"
git add -f __pycache__')"
out="$(run "$t" --id pc1 --file mod.py --old 'return 1' --new 'return 22' --no-ledger --test 'python3 test_mod.py')" || true
check "a mutation under a tracked unchecked-hash __pycache__ did not read red with its own assertion" \
  bash -c 'grep -q "^pc1: red" <<<"$1" && grep -q "pc1|.*MUTANT-py" <<<"$1"' _ "$out"

# node_modules: a fresh worktree carries no ignored directory, so a Node suite would fail on a
# missing module and read red for the wrong reason. The link goes red only when readable.
node_test='if [ -e node_modules/marker ]; then echo "MARKER-PRESENT: reachable"; exit 1; fi; echo "no marker"; exit 0'
t="$(make_repo noderepo "$py_setup"'
printf "node_modules/\n" >.gitignore')"
mkdir -p "$t/node_modules" && : >"$t/node_modules/marker"
out="$(run "$t" --id n1 "${pymut[@]}" --no-ledger --test "$node_test")" || true
check "the witness did not see the reviewed tree's node_modules" bash -c 'grep -q "^n1: red" <<<"$1" && grep -q "n1|.*MARKER-PRESENT" <<<"$1"' _ "$out"
check "removing the witness deleted the reviewed tree's node_modules contents" [ -e "$t/node_modules/marker" ]
t="$(make_repo nestedrepo "$py_setup"'
printf "node_modules/\n" >.gitignore')"
mkdir -p "$scratch/outer/node_modules" "$scratch/outer/sub" && : >"$scratch/outer/node_modules/marker"
git -C "$scratch/nestedrepo" worktree add -q --detach "$scratch/outer/sub/rev" HEAD
out="$(run "$scratch/outer/sub/rev" --id nn1 "${pymut[@]}" --no-ledger --test "$node_test")" || true
check "a worktree under a directory holding node_modules did not get it by walking up" grep -q 'nn1|.*MARKER-PRESENT' <<<"$out"
mkdir -p "$scratch/nestedrepo/node_modules" && : >"$scratch/nestedrepo/node_modules/marker"
out="$(run "$t" --id nc1 "${pymut[@]}" --no-ledger --test "$node_test")" || true
check "a worktree outside the checkout did not get the primary checkout's node_modules" grep -q 'nc1|.*MARKER-PRESENT' <<<"$out"
t="$(make_repo nonodes "$py_setup"'
printf "{\"devDependencies\": {\"playwright\": \"1\"}}\n" >package.json')"
out="$(run "$t" --id nx1 "${pymut[@]}" --no-ledger --test 'echo "Error [ERR_MODULE_NOT_FOUND]: Cannot find package playwright"; exit 1')" || true
check "a missing module was not unknown" bash -c 'grep -q "^nx1: unknown" <<<"$1" && ! grep -q "^nx1: red" <<<"$1"' _ "$out"
out="$(run "$t" --id nx2 "${pymut[@]}" --no-ledger --test 'echo "ASSERTION-FAILED: own message"; exit 1')" || true
check "an unrelated failure in the same tree was not red" grep -q '^nx2: red' <<<"$out"
t="$(make_repo plainrepo "$py_setup")"
out="$(run "$t" --id nl1 "${pymut[@]}" --no-ledger --test 'if [ -L node_modules ]; then echo UNEXPECTED-LINK; exit 1; fi; exit 0')" || true
check "a reviewed tree without node_modules still got a link in its witness" grep -q '^nl1: HOLLOW' <<<"$out"
out="$(run "$t" --id cg1 "${pymut[@]}" --no-ledger --test 'echo "CARGO-TARGET: ${CARGO_TARGET_DIR:-unset}"; exit 1')" || true
check "the witness did not get its own CARGO_TARGET_DIR" grep -Eq 'CARGO-TARGET: .*/worktrees/cg1/target' <<<"$out"
sub_setup="$py_setup"'
printf "node_modules/\n" >.gitignore
mkdir -p own primary mid/pkg && for p in own primary mid/pkg; do printf "{\"dependencies\": {\"x\": \"1\"}}\n" >"$p/package.json"; done'
t="$(make_repo subrepo "$sub_setup")"
mkdir -p "$t/own/node_modules" "$scratch/subrepo/primary/node_modules" "$t/mid/node_modules"
: >"$t/own/node_modules/OWN"; : >"$scratch/subrepo/primary/node_modules/PRIMARY"; : >"$t/mid/node_modules/MID"
sub_test='ls own/node_modules primary/node_modules mid/node_modules 2>&1; exit 1'
out="$(run "$t" --id sn1 "${pymut[@]}" --no-ledger --test "$sub_test")" || true
for m in OWN PRIMARY MID; do
  check "the witness did not get the $m subfolder node_modules" grep -q "sn1| $m\$" <<<"$out"
done
check "removing the witness deleted a subfolder node_modules' contents" \
  [ -e "$t/own/node_modules/OWN" -a -e "$scratch/subrepo/primary/node_modules/PRIMARY" ]
t="$(make_repo subnonodes "$sub_setup")"
# The folder is spelled in pieces where only the output, not the command, is to name it.
out="$(run "$t" --id sx1 "${pymut[@]}" --no-ledger --test 'f=ow; echo "Cannot find package x imported from $PWD/${f}n/card.mjs"; exit 1')" || true
check "a subfolder package's missing module, named in the output, was not unknown" grep -q '^sx1: unknown' <<<"$out"
out="$(run "$t" --id sx2 "${pymut[@]}" --no-ledger --test 'cd own && echo "Cannot find package x"; exit 1')" || true
check "a subfolder package's missing module, named by the command, was not unknown" grep -q '^sx2: unknown' <<<"$out"
out="$(run "$t" --id sx3 "${pymut[@]}" --no-ledger --test 'echo "Cannot find module ./gone"; exit 1')" || true
check "an unmet package the failure does not touch made a red unknown" grep -q '^sx3: red' <<<"$out"
rm "$t/own/package.json"; mkdir -p "$t/stray" && printf '{"dependencies": {}}\n' >"$t/stray/package.json"
out="$(run "$t" --id sx4 "${pymut[@]}" --no-ledger --test 'f=ow; echo "Cannot find module $PWD/${f}n/a"; exit 1')" || true
check "HEAD's package.json was not read once deleted from the working tree" grep -q '^sx4: unknown' <<<"$out"
check "an untracked package.json was read without --with-working-tree" bash -c '! grep -q "stray/package.json" <<<"$1"' _ "$out"
mkdir -p "$scratch/bin-git"
cat >"$scratch/bin-git/git" <<STUB
#!/usr/bin/env bash
case " \$* " in *" ls-tree "*) exit 128 ;; esac
exec '$real_git' "\$@"
STUB
chmod +x "$scratch/bin-git/git"
rc=0; out="$(shim="$scratch/bin-git" run "$t" --id sl1 "${pymut[@]}" --no-ledger --test 'exit 0')" || rc=$?
check "a failed package listing did not stop the run" \
  bash -c '[ "$1" -eq 1 ] && grep -q "could not list the package.json" <<<"$2"' _ "$rc" "$out"
t="$(make_repo subwt "$py_setup"'
mkdir own && printf "{}\n" >own/package.json')"
mkdir -p "$t/own/node_modules/dep" "$t/new/node_modules" "$t/node_modules"
: >"$t/own/node_modules/OWN"; : >"$t/new/node_modules/NEW"; : >"$t/node_modules/ROOT"
# A package inside a node_modules is not one of the tree's: linking for it would write through
# the link into the reviewed tree.
printf '{}\n' >"$t/own/node_modules/dep/package.json"; mkdir -p "$scratch/subwt/own/node_modules/dep/node_modules"; printf '{}\n' >"$t/new/package.json"; printf '# edit\n' >>"$t/test_mod.py"
out="$(run "$t" --with-working-tree --id sw1 "${pymut[@]}" --no-ledger \
  --test 'for d in . own new; do [ -L $d/node_modules ] && ls $d/node_modules; done; exit 1')" || true
check "--with-working-tree did not link the subfolder node_modules" \
  bash -c 'grep -q "sw1| OWN$" <<<"$1" && grep -q "sw1| NEW$" <<<"$1" && grep -q "sw1| ROOT$" <<<"$1"' _ "$out"
check "a link was written into the reviewed tree's node_modules" [ ! -L "$t/own/node_modules/dep/node_modules" ]


mkdir -p "$scratch/bin-uv"
cat >"$scratch/bin-uv/uv" <<'UV'
#!/usr/bin/env bash
[ "${STUB_UV_FAIL:-0}" = 1 ] && { echo "uv: sync failed (stub)" >&2; exit 1; }
mkdir -p .venv && printf '%s\n' "$PWD" >.venv/ran-in && printf '%s\n' "$*" >.venv/args
printf '%s\n' "${UV_PROJECT_ENVIRONMENT-unset}" >.venv/env
UV
chmod +x "$scratch/bin-uv/uv"
uv_setup="$py_setup"'
printf ".venv/\n" >.gitignore
printf "version = 1\n" >uv.lock'
t="$(make_repo uvrepo "$uv_setup")"
mkdir -p "$t/.venv" && printf '%s\n' "$t" >"$t/.venv/ran-in"
out="$(UV_PROJECT_ENVIRONMENT=/nonexistent/shared-venv PATH="$scratch/bin-uv:$PATH" run "$t" --id uv1 "${pymut[@]}" --no-ledger \
  --test 'if [ -L .venv ]; then echo "SYMLINKED-VENV"; exit 1; fi; if [ "$(cat .venv/ran-in 2>/dev/null)" = "$PWD" ]; then echo "SYNCED-HERE: ARGS: $(cat .venv/args); ENV: $(cat .venv/env)"; exit 1; fi; echo "no synced .venv"; exit 0')" || true
check "a repo with a uv.lock did not get a uv sync run inside its witness" grep -q 'uv1|.*SYNCED-HERE' <<<"$out"
check "the sync did not run with --frozen and without UV_PROJECT_ENVIRONMENT" grep -q 'ARGS: sync --frozen --quiet; ENV: unset' <<<"$out"
check "the witness's sync wrote into the reviewed tree's .venv" [ "$(cat "$t/.venv/ran-in")" = "$t" ]
t="$(make_repo nouvrepo "$py_setup")"
out="$(PATH="$scratch/bin-uv:$PATH" run "$t" --id uv2 "${pymut[@]}" --no-ledger --test 'if [ -e .venv ] || [ -L .venv ]; then echo UNEXPECTED-VENV; exit 1; fi; exit 0')" || true
check "a repo without a uv.lock got a .venv in its witness" grep -q '^uv2: HOLLOW' <<<"$out"
check "a repo without a uv.lock was not told its .venv is left unset" grep -q 'no uv.lock at HEAD.*\.venv.*unset' <<<"$out"
t="$(make_repo uvuntracked "$py_setup")"; printf 'version = 1\n' >"$t/uv.lock"
out="$(PATH="$scratch/bin-uv:$PATH" run "$t" --id uv4 "${pymut[@]}" --no-ledger --test 'exit 0')" || true
check "an uncommitted uv.lock was neither synced nor reported" grep -q 'no uv.lock at HEAD' <<<"$out"
t="$(make_repo uvfail "$uv_setup")"
out="$(STUB_UV_FAIL=1 PATH="$scratch/bin-uv:$PATH" run "$t" --id uv3 "${pymut[@]}" --no-ledger --test 'echo RAN; exit 1')" || true
check "a failed uv sync was not reported unknown" grep -q '^uv3: unknown' <<<"$out"

wt_repo="$(make_repo wtrepo 'printf "committed\n" >a.txt; printf "keep\n" >gone.txt; printf "x\n" >.gitignore')"
printf 'edited\n' >"$wt_repo/a.txt"; rm "$wt_repo/gone.txt"; printf 'brand new\n' >"$wt_repo/fresh.txt"
mkdir -p "$wt_repo/.scratch" && printf 'junk\n' >"$wt_repo/.scratch/j.txt"
out="$(run "$wt_repo" --with-working-tree --id wt1 --file a.txt --old edited --new MUTATED --no-ledger \
  --test 'cat a.txt fresh.txt; ls gone.txt .scratch 2>&1; exit 1')" || true
got="$(printf '%s\n' "$out" | sed -n 's/^  wt1| //p' | paste -sd'|')"
case "$got" in 'MUTATED|brand new|'*) ;; *) echo "FAIL: the witness is not the working tree (edit and untracked file expected); got: $got" >&2; fail=1 ;; esac
case "$got" in *'No such file'*'No such file'*) ;; *) echo "FAIL: a deleted file or .scratch/ reached the witness; got: $got" >&2; fail=1 ;; esac
rc=0; out="$(run "$wt_repo" --id wt2 --file a.txt --old edited --new MUTATED --no-ledger --test 'exit 1')" || rc=$?
{ [ "$rc" -eq 2 ] && grep -q 'occurs 0 times' <<<"$out"; } || { echo "FAIL: HEAD-only mode saw the uncommitted edit (exit $rc)" >&2; fail=1; }
out="$(run "$wt_repo" --with-working-tree --id wt3 --file fresh.txt --old 'brand new' --new NEWER --no-ledger --test 'cat fresh.txt; exit 1')" || true
check "an untracked file was not mutable under --with-working-tree" grep -q 'wt3| NEWER' <<<"$out"

crlf_repo="$(make_repo crlfrepo 'printf "* text=auto\n*.crlf text eol=crlf\n" >.gitattributes; printf "one\ntwo\n" >c.crlf')"
out="$(run "$crlf_repo" --id crlf1 --file c.crlf --old $'one\ntwo' --new X --no-ledger --test 'echo RAN; exit 1')" || true
check "a --old that matches HEAD's blob but not the witness's checkout was not reported unknown" \
  bash -c 'grep -q "^crlf1: unknown" <<<"$1" && ! grep -q "RAN" <<<"$1"' _ "$out"

finish multi-axis-code-review/witness-check-env.test.sh
