# Report directory and diff capture

The caller of `multi-axis-code-review/SKILL.md` step 4 runs this before it renders a brief.

## The report directory

The brief carries its own report path, `<dir>/review-<axis>-<n>.md` (`render-brief.py` writes it into the brief; append nothing to the prompt for it), `<axis>` being `standards`, `spec` or `correctness`, `<n>` the issue or PR number (*`<n>` is always a number*, below). `/tmp` is wiped at every boot here and herdr workers never set `$CLAUDE_JOB_DIR`, so these reports — the only record of what each reviewer said — need a home that survives: `~/.cache/agent-reviews/<repo>/`. Never point the report at `./.scratch/` or anywhere under the repo — an untracked file there blocks `git worktree remove` (and so `ship`).

**`<n>` is always a number** (#2393): the issue number from SKILL.md step 2, else the
number of the PR under review (a repo numbers both from one sequence, so they
never collide). Never a branch name: `review_ledger.py` and the sidecar
filenames key on the number, and `render-brief.py` refuses anything else. With
neither an issue nor a PR, file the ticket first (`/file-ticket`).

**Expand `<dir>` yourself before writing the prompt**, and prune anything
untouched for 14 days, the same folder style and retention `job-run` gives
`~/.cache/agent-jobs` — the findings sidecar lives in the same directory as the
prose report, so the same expansion and pruning cover it with no extra
step. `<repo>` must be the repo's own name, not the worktree's — reviews
always run from a task worktree, and `git rev-parse --show-toplevel` there
returns the worktree path. `review_ledger.py cache-dir` is the one place the
directory is chosen (#1527): it keys on the common `.git` and folds the name
with the ledger's `fold_repo`, so a checkout named `agent-skills` writes
`skills/`. Never type the directory or `basename` it yourself:

```
dir=$(python3 ~/.agents/skills/multi-axis-code-review/review_ledger.py cache-dir) || exit 1
mkdir -p "$dir"
# +13, not +14: find's -mtime +N means "older than N+1 days". A rules-wanted file with a line
# stays (#2422): a rule counts on its second occurrence, which can come weeks later.
find "$dir" -maxdepth 1 -type f \( ! -name 'rules-wanted-*' -o -empty \) -mtime +13 -delete
n=<issue number from step 2, else the PR number>
worktree=<the worktree under review>
# Declared generated paths (#1218): the reviewed tree's own
# docs/agents/review-generated-paths.txt, one git pathspec per line, blank lines
# and `#` comments ignored. Goldens, lockfiles and regenerated data stay out of
# every capture; no file means nothing is excluded. `.gitattributes`
# `linguist-generated` marks are not read (#1437): a repo that carries them
# lists the same paths here too, so the capture has one reader.
generated=(); excludes=()
if [ -f "$worktree/docs/agents/review-generated-paths.txt" ]; then
  while IFS= read -r p || [ -n "$p" ]; do   # a last line with no newline still counts
    p=${p%$'\r'}                              # and a CRLF file is not read as paths ending in CR
    case "$p" in ''|'#'*) ;; *) generated+=("$p"); excludes+=(":(exclude)$p") ;; esac
  done <"$worktree/docs/agents/review-generated-paths.txt"
fi
# capture_stat, new_capture and publish_capture live in a script, not here
# (why: tests/skill-md-no-positional.test.sh, #1693).
. ~/.agents/skills/multi-axis-code-review/capture-lib.sh || {
  echo "capture-lib.sh is missing or unreadable: reinstall the skill, never retype the capture" >&2; exit 1; }
```

Then, for a fixed point, the range capture — in the same shell as the preamble,
since the functions it defines do not survive into a separate shell call:

```
type publish_capture >/dev/null 2>&1 ||
  { echo "range review: run the report-directory preamble above first, in this same shell" >&2; exit 1; }
fixed_point=<the fixed point from step 1>
head=$(git -C "$worktree" rev-parse --short HEAD) || exit 1
patch="$dir/diff-$n-$head"               # revision; the protocol adds the per-invocation suffix
tmp=$(new_capture) || exit 1
git -C "$worktree" diff "$fixed_point"...HEAD -- . "${excludes[@]}" >"$tmp" || { rm -f "$tmp"; exit 1; }
capture_stat "$fixed_point...HEAD" || { rm -f "$tmp"; exit 1; }
publish_capture "$tmp" "$patch" || exit 1
```

**Capture the diff once, by the caller** (#937). Those blocks derive the diff
one time into `<dir>/diff-<n>-<revision>-<suffix>.patch` and print its length; every axis prompt
carries that path, that count, and the command that produced it, so three
reviewers read one capture instead of each re-running the same `git diff`.
The axes run in parallel, so the duplication sat on the critical path of all
three. Keep the block runnable shell — `<n>` left unexpanded inside those
quotes is a literal the write and the guard agree on, so the capture lands
under a name no prompt points at and every axis silently falls back. `git -C
"$worktree"` rather than a bare `git diff` because the caller's HEAD is not
always the branch under review.

**Every invocation gets its own capture, and re-captures at the start of every
round.** The name carries the revision and a per-invocation nonce, and the
block publishes by `mv` onto it, so a retry, a re-review begun while
a lagging axis is still reading, and another worktree on the same issue cannot
overwrite each other — and no axis reads a half-written patch. Keying on `<n>`
alone made the hazard *wrongness* while the fallback below tests only for
*absence*: a replaced-but-non-empty patch reads as valid, and three axes
review the wrong tree while still holding the previous round's commit list and
spec context, with no error anywhere (PR #943). Hand every axis of one
invocation the exact path the block printed, never a pattern. More files, not
more lifetime — the 14-day sweep above collects them under this key the same
way.

**Sha-list mode captures the union** (§ Sha-list mode). Run the `$dir` preamble above
first, in the same shell — same directory, same 14-day sweep — then this block instead of the
`git diff` one. The semantics are in § Sha-list mode. What is specific to the block is the
key — a digest of the resolved list rather than a single `HEAD`, since there is
no single revision under review:

```
: "${dir:?sha-list review: run the report-directory preamble above first}"
type publish_capture >/dev/null 2>&1 ||
  { echo "sha-list review: run the report-directory preamble above first, in this same shell" >&2; exit 1; }
set -- <the commits the caller named, space-separated>
[ "$#" -gt 0 ] || { echo "sha-list review: the commit list is empty" >&2; exit 1; }
resolved=""
for s in "$@"; do
  full=$(git -C "$worktree" rev-parse --verify --quiet "$s^{commit}") || {
    echo "sha-list review: '$s' does not resolve to a commit here" >&2; exit 1; }
  if git -C "$worktree" rev-parse --verify --quiet "$full^2" >/dev/null; then
    echo "sha-list review: $full is a merge commit — name the commits it merged" >&2; exit 1
  fi
  resolved="$resolved $full"
done
# Oldest first, by ancestor count: an ancestor always reaches strictly fewer
# commits than its descendant, so a file two named commits both touch reads in
# apply order. Not commit date — two commits landed in the same second sort
# arbitrarily by it, and a test repo builds them all in one. Unrelated commits
# with equal counts tie-break on the sha, so the order is at least stable. The
# awk dedupes, so a sha named twice contributes one diff.
ordered=$(for s in $resolved; do
    printf '%s %s\n' "$(git -C "$worktree" rev-list --count "$s")" "$s"
  done | sort -n -k1,1 -k2,2 | awk -v c=2 '!seen[$c]++ {print $c}')
key=$(printf '%s\n' "$ordered" | git -C "$worktree" hash-object --stdin | cut -c1-12)
patch="$dir/diff-$n-list$key"             # list digest; the protocol adds the suffix
tmp=$(new_capture) || exit 1
for s in $ordered; do
  one=$(git -C "$worktree" show --format='commit %H%n%n    %s%n' --patch "$s" -- . "${excludes[@]}") || {
    rm -f "$tmp"; echo "sha-list review: could not read $s" >&2; exit 1; }
  printf '%s\n' "$one" | grep -q '^diff --git ' || {
    rm -f "$tmp"; echo "sha-list review: $s changes no files (outside the declared generated paths)" >&2; exit 1; }
  printf '%s\n' "$one" >>"$tmp"
done
printf 'captured (sha-list): %s commit(s); declared generated paths excluded: %s\n' \
  "$(set -- $ordered; echo $#)" "${generated[*]:-none}"
publish_capture "$tmp" "$patch" || exit 1
```

In this mode the provenance every axis prompt carries is **this per-commit
`git show` loop and the resolved list**, not a `git diff` range — a range is
the thing the mode refuses to invent, and an axis handed one would re-derive
the contaminated diff the moment its file went missing.

The command stays in the prompt as the provenance record and as the fallback:
an axis whose diff file is missing or empty re-derives with it and says so in
its report, rather than reviewing nothing.

## Sha-list mode

When the caller names **commits** rather than a fixed point — N landed shas,
not necessarily contiguous — this is **sha-list mode**, and there is no fixed
point to pin. Take it whenever the request is a list of commits; never pick one
of them as a fixed point and build a range around it. That invention is the
failure the mode exists to prevent (#932): #897's closing ticket hands the
spec-level review a sha list precisely so a review on a shared `main` cannot
sweep in other people's merged work.

**What the three-dot semantics become.** Three-dot exists to compare against
the merge-base, so commits that landed on the base after the fork point stay
out of the diff. With no single fixed point there is no merge-base to take, so
the list does that job instead, and more narrowly: each named commit is read
against **its own first parent**, and the capture is those per-commit diffs
concatenated, oldest first. A commit nobody named cannot appear, however it is
interleaved — which is a tighter guarantee than three-dot gives, since
three-dot still carries everything on the branch side of the fork point. The
two-dot form is what the mode is a defence against: in the #888 second-model
trial one two-dot comparison read 18 files and 1080 deletions of other
people's merged work, against 2 files and 37 insertions three-dot.

The axes read the union as **one change**. A file two named commits both touch
appears twice in the capture; that is the same file edited in sequence, not two
conflicting versions of it, and the oldest-first order is what makes it read
that way.

The union is a **set of changes, not a final-state diff**. The last hunk set
for a file is that commit's change to it, not the file as it now stands, and
nothing in the capture shows the final state of a file two named commits
touched. An axis that reads the last hunk set as "the change to this file"
reviews an intermediate — the same shape of misread as #937's
replaced-but-non-empty patch: readable, plausible, and not what the reader
thinks it is. Say so in the prompt alongside the capture path.

**Every malformed list refuses by name.** An empty list, a sha that does not
resolve here, a merge commit (no single parent diff to take — name the commits
it merged instead), and a named commit that changes no files each stop the
review with a message saying which. None of them may reach the axes as "no
changes found": a review that silently found nothing is indistinguishable from
a clean one.

The capture block is above (*Sha-list mode captures the union*). SKILL.md step 2 reads the spec off the named commits'
messages, and steps 3 to 5 do not know which mode produced the patch.
