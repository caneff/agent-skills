#!/usr/bin/env bash
# Guards #932: N non-contiguous landed commits reviewed as one change, with
# the axes seeing the union of those commits' own diffs. A review on a shared
# `main` must never sweep in other people's merged work — the two-dot form of
# one #888 comparison read 18 files and 1080 deletions of exactly that.
# Runs the documented capture block for real against a scratch repo with
# unrelated commits interleaved.
# BASH_SOURCE rather than `git rev-parse --show-toplevel`, and GIT_* scrubbed:
# a caller's leaked GIT_DIR/GIT_WORK_TREE would point git at the caller's repo
# (#620).
set -euo pipefail
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
skill="$here/references/capture.md"
[ -f "$skill" ] || { echo "FAIL: missing $skill" >&2; exit 1; }
# The block runs it; named here so a change to what it imports selects this suite.
[ -f "$here/review_ledger.py" ] || { echo "FAIL: missing $here/review_ledger.py" >&2; exit 1; }

fail=0
recipe="$(awk '
  /^```$/ { if (inb) { if (buf ~ /sha-list review/) printf "%s", buf; buf = ""; inb = 0 }
            else inb = 1
            next }
  inb { buf = buf $0 "\n" }
' "$skill")"
case "$recipe" in
  *'sha-list review'*) ;;
  *) echo "FAIL: could not extract the sha-list capture block from $skill" >&2; exit 1 ;;
esac

scratch="$(mktemp -d)" || { echo "FAIL: mktemp -d" >&2; exit 1; }
trap 'rm -rf "$scratch"' EXIT

# Three commits to review, with somebody else's work interleaved between each
# pair — the shape of a shared `main`.
(
  cd "$scratch"
  git init -q -b main repo
  cd repo
  . "$here/../tests/fixture-identity.sh"
  fixture_identity "$scratch/repo" "$scratch" || exit 1
  echo base >base.txt; git add base.txt; git commit -qm base
  echo one >keep-a.txt;  git add keep-a.txt;  git commit -qm "keep A"
  echo x >other-x.txt;   git add other-x.txt; git commit -qm "somebody else X"
  echo two >keep-b.txt;  git add keep-b.txt;  git commit -qm "keep B"
  echo y >other-y.txt;   git add other-y.txt; git commit -qm "somebody else Y"
  echo three >keep-c.txt; git add keep-c.txt; git commit -qm "keep C"
  echo z >other-z.txt;   git add other-z.txt; git commit -qm "somebody else Z"
  echo again >>keep-a.txt; git commit -qam "keep D"   # touches keep-a.txt again
  git commit -q --allow-empty -m "an empty commit"
  git checkout -q -b side main
  echo s >side.txt; git add side.txt; git commit -qm side
  git checkout -q main
  git merge -q --no-ff -m "a merge" side
) || { echo "FAIL: could not build the scratch repo" >&2; exit 1; }
repo="$scratch/repo"
sha() { git -C "$repo" rev-parse "$(git -C "$repo" log --format='%H %s' | grep -F -m1 -- "$1" | cut -d' ' -f1)"; }
a="$(sha 'keep A')"; b="$(sha 'keep B')"; c="$(sha 'keep C')"
d="$(sha 'keep D')"
empty="$(sha 'an empty commit')"; merge="$(sha 'a merge')"

# `dir`, `n`, `worktree` and the publish functions come from capture.md's preamble
# (#948), run for real ahead of the block, with HOME scratched so its sweep
# and its directory are the test's own. This block's own refusal when the
# preamble was not run is checked below.
preamble="$(awk '
  /^```/ { if (inb) { if (index(buf, "capture-lib.sh")) printf "%s", buf; buf = ""; inb = 0 }
           else inb = 1
           next }
  inb { buf = buf $0 "\n" }
' "$skill")"
case "$preamble" in
  *'capture-lib.sh'*) ;;
  *) echo "FAIL: could not extract the report-directory preamble from $skill" >&2; exit 1 ;;
esac
# The preamble names the installed script and HOME is scratched below: run this
# checkout's own `review_ledger.py cache-dir`, the one the branch ships.
installed='~/.agents/skills/multi-axis-code-review'
preamble="${preamble//"$installed"/$here}"
mkdir -p "$scratch/home"
scratch_dir="$scratch/home/.cache/agent-reviews/repo"
run_block() { # <shas...> -> the block's output; exit status is the block's
  # 2>&1: the refusals this suite reports on are written to stderr, so a
  # caller that prints "$out" in a FAIL line would otherwise print nothing.
  { printf '%s\n' "$preamble"; printf '%s\n' "$recipe"; } |
    sed -e "s|^n=<.*|n=932|" \
        -e "s|^worktree=<.*|worktree=$repo|" \
        -e "s|^set -- <.*|set -- $*|" >"$scratch/block.sh"
  ( cd "$repo" && HOME="$scratch/home" bash "$scratch/block.sh" 2>&1 )
}

out="$(run_block "$c" "$a" "$b")" || { echo "FAIL: the block refused a good three-sha list" >&2; fail=1; }
patch="$(printf '%s\n' "$out" | tail -1 | awk '{print $NF}')"
# The preamble's 14-day `find -delete` ran for real: it must have run over the
# test's own directory, never the developer's ~/.cache. A HOME that failed to
# scratch would otherwise still pass on the developer's real report directory.
case "$patch" in
  "$scratch_dir"/*) ;;
  *) echo "FAIL: the capture landed at '$patch', outside the scratch HOME $scratch_dir" >&2; fail=1 ;;
esac
if [ -z "$patch" ] || [ ! -s "$patch" ]; then
  echo "FAIL: the block published no capture for a three-sha list" >&2
  fail=1
else
  for f in keep-a.txt keep-b.txt keep-c.txt; do
    grep -q "^diff --git a/$f" "$patch" ||
      { echo "FAIL: the capture is missing the named commit touching $f" >&2; fail=1; }
  done
  # The whole point: interleaved commits nobody named are not in the union.
  for f in other-x.txt other-y.txt side.txt; do
    if grep -q "$f" "$patch"; then
      echo "FAIL: the capture swept in $f, which no named commit touches" >&2
      fail=1
    fi
  done
  # Oldest first, so a file two named commits both touch reads in apply order.
  order="$(awk '/^commit /{printf "%s ", $2}' "$patch")"
  case "$order" in
    "$a $b $c "*) ;;
    *) echo "FAIL: the capture orders the commits '$order', not oldest-first '$a $b $c' (named c,a,b)" >&2; fail=1 ;;
  esac
  # A sha named twice is one commit, not two copies of its diff.
  if dupe_out="$(run_block "$a" "$b" "$a")"; then
    dupes="$(printf '%s\n' "$dupe_out" | tail -1 | awk '{print $NF}')"
    hits="$(grep -c '^diff --git a/keep-a.txt' "$dupes" || true)"
    [ "$hits" -eq 1 ] ||
      { echo "FAIL: a sha named twice put its diff in the capture $hits times" >&2; fail=1; }
  else
    echo "FAIL: the block refused a list naming one sha twice: $dupe_out" >&2
    fail=1
  fi

  # Two named shas touching one file: both changes are in the capture, in
  # apply order. The union is a set of changes, not a final-state diff, so
  # neither hunk set is the file as it now stands.
  if overlap_out="$(run_block "$d" "$a")"; then
    overlap="$(printf '%s\n' "$overlap_out" | tail -1 | awk '{print $NF}')"
    sets="$(grep -c '^diff --git a/keep-a.txt' "$overlap" || true)"
    [ "$sets" -eq 2 ] ||
      { echo "FAIL: two named shas touching keep-a.txt gave $sets hunk sets, not 2" >&2; fail=1; }
    ovorder="$(awk '/^commit /{printf "%s ", $2}' "$overlap")"
    [ "$ovorder" = "$a $d " ] ||
      { echo "FAIL: the overlapping capture orders '$ovorder', not '$a $d '" >&2; fail=1; }
    # The creating commit's hunk must still be there: a final-state diff of
    # the two would show only the later append.
    grep -q '^+one$' "$overlap" ||
      { echo "FAIL: the capture lost the first named commit's change to keep-a.txt" >&2; fail=1; }
  else
    echo "FAIL: the block refused two named shas touching one file: $overlap_out" >&2
    fail=1
  fi

  # A list of one is a list, not a fixed point: b's own first-parent diff, not
  # everything that landed after b. This is the shape a caller reaches for
  # first, after a single squash-merge.
  if one_out="$(run_block "$b")"; then
    one="$(printf '%s\n' "$one_out" | tail -1 | awk '{print $NF}')"
    grep -q '^diff --git a/keep-b.txt' "$one" ||
      { echo "FAIL: a one-element list lost its own commit's diff" >&2; fail=1; }
    for f in keep-c.txt other-y.txt other-z.txt keep-a.txt; do
      if grep -q "$f" "$one"; then
        echo "FAIL: a one-element list swept in $f — it was read as a fixed point" >&2
        fail=1
      fi
    done
  else
    echo "FAIL: the block refused a one-element sha list: $one_out" >&2
    fail=1
  fi
fi

# #776's recurring defect: an absent or malformed answer read as a benign one.
# None of these may review as "no changes found" — each refuses by name.
# The diagnosis is part of the refusal, not decoration: a merge commit reported
# as "changes no files" is a true exit status attached to a false reason, and
# the caller retries the wrong thing. Each case names its own cause.
refuses() { # <label> <needle> <shas...>
  local label="$1" needle="$2"; shift 2
  local o
  if o="$(run_block "$@" 2>&1)"; then
    echo "FAIL: the block accepted $label instead of refusing it" >&2
    fail=1
  elif ! printf '%s' "$o" | grep -qF "$needle"; then
    echo "FAIL: the block refused $label without naming why ($needle): $o" >&2
    fail=1
  fi
}
refuses 'an empty sha list' 'sha-list review: the commit list is empty'
refuses 'a sha that does not resolve' 'does not resolve to a commit' \
  "$a" 0000000000000000000000000000000000000000
refuses 'a merge commit' 'is a merge commit' "$a" "$merge"
refuses 'a commit that changes no files' 'changes no files' "$a" "$empty"

# Pasted without capture.md's preamble, `dir` is unset: the block must say so rather
# than write its capture to the filesystem root or silently produce nothing.
printf '%s\n' "$recipe" |
  sed -e "s|^set -- <.*|set -- $a|" >"$scratch/nodir.sh"
if nodir_out="$( cd "$scratch" && unset dir; bash "$scratch/nodir.sh" 2>&1 )"; then
  echo "FAIL: the block ran with no report directory set" >&2
  fail=1
elif ! printf '%s' "$nodir_out" | grep -qF 'run the report-directory preamble'; then
  echo "FAIL: the block refused an unset report directory for the wrong reason: $nodir_out" >&2
  fail=1
fi

# The same list captured twice in one shell: two distinct final paths, the
# first still there afterwards (the mode's own name is a digest of the list, so
# only the protocol's suffix can tell the two invocations apart).
{ printf '%s\n' "$preamble"; printf '%s\n' "$recipe"; printf '%s\n' "$recipe"; } |
  sed -e "s|^n=<.*|n=932|" -e "s|^worktree=<.*|worktree=$repo|" -e "s|^set -- <.*|set -- $a|" >"$scratch/twice.sh"
twice_out="$( cd "$repo" && HOME="$scratch/home" bash "$scratch/twice.sh" 2>&1 )" ||
  { echo "FAIL: two same-list captures in one shell did not both publish: $twice_out" >&2; fail=1; }
tw1="$(printf '%s\n' "$twice_out" | grep ' /' | sed -n 1p | awk '{print $NF}')"
tw2="$(printf '%s\n' "$twice_out" | grep ' /' | sed -n 2p | awk '{print $NF}')"
if [ -z "$tw1" ] || [ -z "$tw2" ] || [ "$tw1" = "$tw2" ]; then
  echo "FAIL: two captures of one list in one shell share a final path: '$tw1' '$tw2'" >&2
  fail=1
elif [ ! -s "$tw1" ]; then
  echo "FAIL: the second same-list capture replaced the first at $tw1" >&2
  fail=1
fi

# The preamble ran in a different shell (an agent's Bash calls share none), so
# its functions are missing though `dir` is set: refused by name, not a bare
# "command not found".
printf '%s\n' "$recipe" |
  sed -e "s|^set -- <.*|set -- $a|" >"$scratch/nofunc.sh"
if nofunc_out="$( cd "$repo" && dir="$scratch_dir" n=932 worktree="$repo" bash "$scratch/nofunc.sh" 2>&1 )"; then
  echo "FAIL: the block ran without the preamble's functions" >&2
  fail=1
elif ! printf '%s' "$nofunc_out" | grep -qF 'in this same shell'; then
  echo "FAIL: the block refused missing preamble functions without saying why: $nofunc_out" >&2
  fail=1
fi

# No temp file left behind to be handed to an axis or to stall merge-cleanup.
leftovers="$(find "$scratch_dir" -maxdepth 1 -type f ! -name '*.patch' | wc -l)"
[ "$leftovers" -eq 0 ] ||
  { echo "FAIL: the block left $leftovers non-patch file(s) beside the captures" >&2; fail=1; }

# #1218: a declared generated path stays out of the union too. The declaration is
# read from the reviewed tree, so it sits untracked beside the commit it filters.
mkdir -p "$repo/gen" "$repo/docs/agents"
printf 'regenerated\n' >"$repo/gen/data.json"
printf 'real\n' >>"$repo/keep-a.txt"
git -C "$repo" add gen keep-a.txt && git -C "$repo" commit -qm "gen and real"
g="$(git -C "$repo" rev-parse HEAD)"
printf 'gen/\n' >"$repo/docs/agents/review-generated-paths.txt"
gen_out="$(run_block "$g")" || { echo "FAIL: the block refused a commit with generated and real changes: $gen_out" >&2; fail=1; }
gen_patch="$(printf '%s\n' "$gen_out" | tail -1 | awk '{print $NF}')"
if [ ! -s "$gen_patch" ]; then
  echo "FAIL: no capture for the generated-path commit: $gen_out" >&2; fail=1
else
  grep -q '^diff --git a/keep-a.txt' "$gen_patch" || { echo "FAIL: the real change is missing from the capture" >&2; fail=1; }
  ! grep -q 'gen/data.json' "$gen_patch" || { echo "FAIL: the declared generated file is in the capture" >&2; fail=1; }
  printf '%s\n' "$gen_out" | grep -q 'declared generated paths excluded: gen/' ||
    { echo "FAIL: no line naming the excluded generated paths: $gen_out" >&2; fail=1; }
fi

if [ "$fail" -eq 0 ]; then
  echo "PASS multi-axis-code-review/sha-list.test.sh"
else
  exit 1
fi
