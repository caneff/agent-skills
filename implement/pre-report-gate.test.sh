#!/usr/bin/env bash
# Contract test for pre-report-gate.sh: run inside a throwaway repo, assert
# exit 0 + pass line on a clean tree with an ancestor sha, non-zero + a
# one-line reason on a dirty tree or a sha off the branch.
# Run: bash implement/pre-report-gate.test.sh
set -uo pipefail
# A caller's leaked GIT_DIR/GIT_WORK_TREE/GIT_INDEX_FILE/GIT_COMMON_DIR/
# GIT_OBJECT_DIRECTORY/GIT_ALTERNATE_OBJECT_DIRECTORIES would point the repo
# init below at that caller's repo instead of $tmp — and this test must
# never touch the real skills checkout.
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
gate="$here/pre-report-gate.sh"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# A throwaway repo: two commits on main, one commit on an abandoned branch.
repo="$tmp/repo"
git init -q -b main "$repo"
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/../tests/fixture-identity.sh"
fixture_identity "$repo" "$tmp" || exit 2
echo one > "$repo/a.txt"; git -C "$repo" add -A; git -C "$repo" commit -qm one
first=$(git -C "$repo" rev-parse HEAD)
echo two >> "$repo/a.txt"; git -C "$repo" commit -qam two
tip=$(git -C "$repo" rev-parse HEAD)
git -C "$repo" checkout -q -b sidetrack "$first"
echo side > "$repo/b.txt"; git -C "$repo" add -A; git -C "$repo" commit -qm side
offbranch=$(git -C "$repo" rev-parse HEAD)
git -C "$repo" checkout -q main

fails=0
run() {
  local name=$1 want=$2 sha=$3 needle=${4:-}
  local out rc
  out=$(cd "$repo" && bash "$gate" "$sha" 2>&1)
  rc=$?
  if [ "$rc" != "$want" ]; then
    echo "FAIL: $name — want exit $want, got $rc"; echo "  out: $out"; fails=1; return
  fi
  if [ -n "$needle" ] && [[ "$out" != *"$needle"* ]]; then
    echo "FAIL: $name — output missing '$needle'"; echo "  out: $out"; fails=1; return
  fi
  echo "PASS: $name"
}

run "clean tree, sha on the branch passes" 0 "$tip" "pre-report gate: clean tree"
run "an older commit on the branch is an ancestor" 0 "$first"
run "a sha off the branch fails" 1 "$offbranch" "not an ancestor"
run "a sha git cannot resolve is exit 2" 2 nosuchsha "cannot resolve"

# Dirty tree: an untracked file is as blocking as a modified one.
echo scratch > "$repo/untracked.txt"
run "untracked file fails the gate" 1 "$tip" "uncommitted"
rm "$repo/untracked.txt"
echo three >> "$repo/a.txt"
run "modified file fails the gate" 1 "$tip" "uncommitted"
git -C "$repo" checkout -q -- a.txt

# A leftover .scratch/ does not block (#1699): it is git-ignored, and
# merge-cleanup discards it once the branch lands. The pass line says so
# rather than calling it clear.
mkdir -p "$repo/.scratch"
echo leftover > "$repo/.scratch/leftover.txt"
echo '.scratch/' > "$repo/.gitignore"
git -C "$repo" add .gitignore; git -C "$repo" commit -qm gitignore
tip=$(git -C "$repo" rev-parse HEAD)
run ".scratch/ with content passes the gate" 0 "$tip" ".scratch/ left for merge-cleanup"

# The check is repo-wide, not cwd-relative: a worker's shell can sit in a
# subdirectory when it calls the gate by absolute path.
mkdir -p "$repo/sub"
out=$(cd "$repo/sub" && bash "$gate" "$tip" 2>&1); rc=$?
if [ "$rc" = 0 ] && [[ "$out" == *".scratch/ left for merge-cleanup"* ]]; then
  echo "PASS: .scratch/ content is seen from a subdirectory too"
else
  echo "FAIL: .scratch/ from a subdirectory — want exit 0 + 'left for merge-cleanup', got $rc: $out"; fails=1
fi
rmdir "$repo/sub"

rm -rf "$repo/.scratch"
mkdir -p "$repo/.scratch"
run "empty .scratch/ dir passes" 0 "$tip" ".scratch/ clear"
rmdir "$repo/.scratch"

# An unreadable .scratch/ is not called clear: the line is informational
# now, but it must not claim what it could not read (root ignores
# directory permissions, so this case is skipped under root).
if [ "$(id -u)" != "0" ]; then
  mkdir -p "$repo/.scratch"
  echo hidden > "$repo/.scratch/hidden.txt"
  chmod 000 "$repo/.scratch"
  out=$(cd "$repo" && bash "$gate" "$tip" 2>&1); rc=$?
  chmod 755 "$repo/.scratch"
  if [ "$rc" = 0 ] && [[ "$out" == *".scratch/ unreadable"* ]] && [[ "$out" != *".scratch/ clear"* ]]; then
    echo "PASS: an unreadable .scratch/ is not reported clear"
  else
    echo "FAIL: unreadable .scratch/ — want exit 0 and '.scratch/ unreadable', got $rc: $out"; fails=1
  fi
  rm -rf "$repo/.scratch"
else
  echo "SKIP: unreadable .scratch/ case (running as root)"
fi

# The merge check: on an implement-<n> branch the gate runs fix-check.sh,
# so a finding with no disposition, or a `fixed` sha off the branch,
# stops the worker before "PR up". The check itself has its own suite
# (fix_check*_test.py); what is pinned here is that the gate runs it, from
# a linked worktree, and quotes its answer.
git -C "$repo" remote add origin "$repo"
git -C "$repo" fetch -q origin
git -C "$repo" remote set-head origin main
cache_home="$tmp/home"
reviews="$cache_home/.cache/agent-reviews/$(basename "$repo")"
mkdir -p "$reviews"
git -C "$repo" worktree add -q -b implement-7 "$tmp/implement-7" main
echo fix > "$tmp/implement-7/fix.txt"; git -C "$tmp/implement-7" add -A; git -C "$tmp/implement-7" commit -qm fix
wt_tip=$(git -C "$tmp/implement-7" rev-parse HEAD)
wt() { (cd "$tmp/implement-7" && HOME="$cache_home" "$@" bash "$gate" "$wt_tip" 2>&1); }
# fix-check also wants the row `review_ledger.py append` writes for each
# review that ran, carrying the sha256 of the sidecar as it is now: call
# this after the sidecars are final.
ran_rows() {
  for a in standards spec correctness; do
    printf '{"repo": "repo", "ticket": %s, "tickets": [%s], "type": "%s", "sidecar_sha256": "%s", "status": {"fields": {"findings": {"status": "known"}}}}\n' \
      "$1" "$1" "$a" "$(sha256sum <"$reviews/findings-$a-$1.jsonl" | cut -d' ' -f1)"
  done
}
for a in standards spec correctness; do : >"$reviews/findings-$a-7.jsonl"; : >"$reviews/findings-$a-7.done"; done
: >"$cache_home/.cache/agent-reviews/ledger.jsonl"
printf '%s\n' '{"id": "S1", "axis": "standards", "severity": "hard", "file": "f", "title": "t"}' >"$reviews/findings-standards-7.jsonl"
ran_rows 7 >>"$cache_home/.cache/agent-reviews/ledger.jsonl"

out=$(wt env); rc=$?
if [ "$rc" = 1 ] && [[ "$out" == *"no disposition for S1"* ]]; then
  echo "PASS: a finding with no disposition fails the gate, naming the id"
else
  echo "FAIL: undisposed finding — want exit 1 naming S1, got $rc: $out"; fails=1
fi

printf '%s\n' "{\"id\": \"S1\", \"outcome\": \"fixed\", \"sha\": \"$wt_tip\"}" >"$reviews/dispositions-7.jsonl"
out=$(wt env); rc=$?
if [ "$rc" = 0 ] && [[ "$out" == *"1 findings, each disposed once"* ]]; then
  echo "PASS: a disposed review passes and the pass line quotes the check"
else
  echo "FAIL: disposed review — want exit 0 + the check's line, got $rc: $out"; fails=1
fi

# No variable waives the check: an exported reason leaves a missing
# dispositions file a refusal.
rm "$reviews/dispositions-7.jsonl"
out=$(wt env PRE_REPORT_NO_FIX_CHECK="no review wave"); rc=$?
if [ "$rc" = 1 ] && [[ "$out" == *"dispositions-7.jsonl is missing"* ]] && [[ "$out" != *"waived"* ]]; then
  echo "PASS: PRE_REPORT_NO_FIX_CHECK waives nothing"
else
  echo "FAIL: waiver — want exit 1 + 'dispositions-7.jsonl is missing' and no 'waived', got $rc: $out"; fails=1
fi

# A check that could not run (no fix_check.py beside the gate) is an
# environment error, exit 2, never a refusal the worker is told to fix.
mkdir -p "$tmp/lonely/implement"
cp "$gate" "$tmp/lonely/implement/pre-report-gate.sh"
cp "$here/fix-check.sh" "$tmp/lonely/implement/fix-check.sh"
out=$(cd "$tmp/implement-7" && HOME="$cache_home" bash "$tmp/lonely/implement/pre-report-gate.sh" "$wt_tip" 2>&1); rc=$?
if [ "$rc" = 2 ] && [[ "$out" == *"could not run"* ]]; then
  echo "PASS: a check that cannot run is exit 2, not a refusal"
else
  echo "FAIL: check cannot run — want exit 2 + 'could not run', got $rc: $out"; fails=1
fi
git -C "$repo" worktree remove --force "$tmp/implement-7"

# A slice of a spec run: dispatch recorded its base as spec-<p>, so the
# gate passes with no review files at all, and every other check still
# holds. A branch with no recorded base and no dispositions still fails.
git -C "$repo" worktree add -q -b implement-8 "$tmp/implement-8" main
git -C "$repo" config branch.implement-8.base spec-2
git -C "$repo" branch -q spec-2 main; git -C "$repo" fetch -q origin  # the live integration branch the key names
# fix-check asks GitHub through the slug of origin, so origin is named as a GitHub repo from here on.
git -C "$repo" remote set-url origin https://github.com/o/r.git
echo slice > "$tmp/implement-8/slice.txt"; git -C "$tmp/implement-8" add -A; git -C "$tmp/implement-8" commit -qm slice
slice_tip=$(git -C "$tmp/implement-8" rev-parse HEAD)
# fix-check reads the slice PR's base off GitHub; before `gh pr create` there is none.
mkdir -p "$tmp/fakebin"
printf '#!/usr/bin/env bash\n[ "$1 $2" = "pr list" ] && { echo "[]"; exit 0; }\nexit 1\n' >"$tmp/fakebin/gh"; chmod +x "$tmp/fakebin/gh"
slice() { local sha=$1; shift; (cd "$tmp/implement-8" && HOME="$cache_home" PATH="$tmp/fakebin:$PATH" "$@" bash "$gate" "$sha" 2>&1); }
out=$(slice "$slice_tip" env); rc=$?
if [ "$rc" = 0 ] && [[ "$out" == *"slice of spec-2"* ]]; then
  echo "PASS: a slice branch with no dispositions passes, naming its recorded base"
else
  echo "FAIL: slice branch — want exit 0 + 'slice of spec-2', got $rc: $out"; fails=1
fi
echo dirty > "$tmp/implement-8/dirty.txt"
out=$(slice "$slice_tip" env); rc=$?
if [ "$rc" = 1 ] && [[ "$out" == *"uncommitted"* ]]; then
  echo "PASS: a slice branch with a dirty tree still fails"
else
  echo "FAIL: dirty slice — want exit 1 + 'uncommitted', got $rc: $out"; fails=1
fi
rm "$tmp/implement-8/dirty.txt"
out=$(slice "$offbranch" env); rc=$?
if [ "$rc" = 1 ] && [[ "$out" == *"not an ancestor"* ]]; then
  echo "PASS: a slice branch reporting a sha off the branch still fails"
else
  echo "FAIL: non-ancestor on a slice — want exit 1 + 'not an ancestor', got $rc: $out"; fails=1
fi
mkdir -p "$tmp/implement-8/.scratch"; echo left > "$tmp/implement-8/.scratch/left.txt"
out=$(slice "$slice_tip" env); rc=$?
if [ "$rc" = 0 ] && [[ "$out" == *".scratch/ left for merge-cleanup"* ]]; then
  echo "PASS: a slice branch with a non-empty .scratch/ passes"
else
  echo "FAIL: .scratch/ on a slice — want exit 0 + 'left for merge-cleanup', got $rc: $out"; fails=1
fi
rm -rf "$tmp/implement-8/.scratch"
git -C "$repo" worktree remove --force "$tmp/implement-8"

git -C "$repo" worktree add -q -b implement-9 "$tmp/implement-9" main
echo plain > "$tmp/implement-9/plain.txt"; git -C "$tmp/implement-9" add -A; git -C "$tmp/implement-9" commit -qm plain
out=$(cd "$tmp/implement-9" && HOME="$cache_home" bash "$gate" HEAD 2>&1); rc=$?
if [ "$rc" = 1 ] && [[ "$out" == *"dispositions-9.jsonl is missing"* ]]; then
  echo "PASS: a branch with no recorded base and no dispositions still fails"
else
  echo "FAIL: no base, no dispositions — want exit 1 + 'dispositions-9.jsonl is missing', got $rc: $out"; fails=1
fi
git -C "$repo" worktree remove --force "$tmp/implement-9"

# The fix round of a spec run happens on spec-<n>, its integration
# branch, and its review is keyed on the spec number: the gate runs the merge
# check there too, against spec-<n> itself.
git -C "$repo" worktree add -q -b spec-6 "$tmp/spec-6" main
echo fix > "$tmp/spec-6/spec-fix.txt"; git -C "$tmp/spec-6" add -A; git -C "$tmp/spec-6" commit -qm spec-fix
spec_tip=$(git -C "$tmp/spec-6" rev-parse HEAD)
for a in standards spec correctness; do : >"$reviews/findings-$a-6.jsonl"; : >"$reviews/findings-$a-6.done"; done
printf '%s\n' '{"id": "P1", "axis": "spec", "severity": "hard", "file": "f", "title": "t"}' >"$reviews/findings-spec-6.jsonl"
ran_rows 6 >>"$cache_home/.cache/agent-reviews/ledger.jsonl"
out=$(cd "$tmp/spec-6" && HOME="$cache_home" bash "$gate" HEAD 2>&1); rc=$?
if [ "$rc" = 1 ] && [[ "$out" == *"no disposition for P1"* ]]; then
  echo "PASS: a spec-<n> branch with an undisposed finding of the spec review fails"
else
  echo "FAIL: spec review undisposed — want exit 1 + 'no disposition for P1', got $rc: $out"; fails=1
fi
printf '%s\n' "{\"id\": \"P1\", \"outcome\": \"fixed\", \"sha\": \"$spec_tip\"}" >"$reviews/dispositions-6.jsonl"
out=$(cd "$tmp/spec-6" && HOME="$cache_home" bash "$gate" HEAD 2>&1); rc=$?
if [ "$rc" = 0 ] && [[ "$out" == *"1 findings, each disposed once"* ]]; then
  echo "PASS: a spec-<n> branch with every finding disposed passes, quoting the check"
else
  echo "FAIL: spec review disposed — want exit 0 + the check's line, got $rc: $out"; fails=1
fi
git -C "$repo" worktree remove --force "$tmp/spec-6"

# Off an implement-<n> branch there is no ticket to look a sidecar up by: the
# gate still passes and says the sidecar was not looked for.
out=$(cd "$repo" && HOME="$cache_home" bash "$gate" "$(git -C "$repo" rev-parse HEAD)" 2>&1); rc=$?
if [ "$rc" = 0 ] && [[ "$out" == *"not implement-<n>"* ]]; then
  echo "PASS: a non-implement branch passes and says dispositions were not looked for"
else
  echo "FAIL: non-implement branch — want exit 0 + 'not implement-<n>', got $rc: $out"; fails=1
fi

# A git call that fails is never read as a benign answer: a failed `git
# status` is not a clean tree, and a failed branch lookup is not "not an
# implement branch". A fake git fails exactly one subcommand with git's own
# words and passes everything else to the real git.
realgit=$(command -v git)
mkdir -p "$tmp/failbin"
cat >"$tmp/failbin/git" <<FAKE
#!/usr/bin/env bash
case "\$*" in
  *"\${FAIL_GIT:-__none__}"*) echo "fatal: simulated failure of git \$*" >&2; exit 128 ;;
  *"\${WARN_GIT:-__none__}"*) echo "warning: simulated warning" >&2 ;;
esac
exec "$realgit" "\$@"
FAKE
chmod +x "$tmp/failbin/git"
failing() { (cd "$repo" && PATH="$tmp/failbin:$PATH" FAIL_GIT="$1" bash "$gate" "$(git -C "$repo" rev-parse HEAD)" 2>&1); }
out=$(failing "status --porcelain"); rc=$?
if [ "$rc" = 2 ] && [[ "$out" == *"simulated failure of git status"* ]] && [[ "$out" != *"clean tree"* ]]; then
  echo "PASS: a failed git status is exit 2 with git's words, not a clean tree"
else
  echo "FAIL: failed git status — want exit 2 + git's words and no 'clean tree', got $rc: $out"; fails=1
fi
# A warning on a git call that succeeds is no file name and no branch name.
for call in "status --porcelain" "rev-parse --abbrev-ref HEAD"; do
  out=$(cd "$repo" && PATH="$tmp/failbin:$PATH" WARN_GIT="$call" bash "$gate" "$(git -C "$repo" rev-parse HEAD)" 2>&1); rc=$?
  if [ "$rc" = 0 ] && [[ "$out" != *"simulated warning"* ]]; then
    echo "PASS: a warning from a successful git $call is kept out of the verdict"
  else
    echo "FAIL: warning from git $call — want exit 0 and no warning text, got $rc: $out"; fails=1
  fi
done
out=$(failing "rev-parse --abbrev-ref HEAD"); rc=$?
if [ "$rc" = 2 ] && [[ "$out" == *"simulated failure of git rev-parse --abbrev-ref"* ]] && [[ "$out" != *"not implement-<n>"* ]]; then
  echo "PASS: a failed branch lookup is exit 2 with git's words, not 'not an implement branch'"
else
  echo "FAIL: failed branch lookup — want exit 2 + git's words, got $rc: $out"; fails=1
fi

out=$(cd "$repo" && bash "$gate" 2>&1); rc=$?
if [ "$rc" = 2 ] && [[ "$out" == *"usage"* ]]; then
  echo "PASS: no sha argument is a usage error"
else
  echo "FAIL: no sha argument — want exit 2 + usage, got $rc: $out"; fails=1
fi

[ "$fails" = 0 ] && echo "ALL PASS" || { echo "FAILURES"; exit 1; }
