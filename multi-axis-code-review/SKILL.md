---
name: multi-axis-code-review
description: Review the changes since a fixed point (commit, branch, tag, or merge-base) — or the union of a list of landed shas — along three axes — Standards (does the code follow this repo's documented coding standards, the Fowler smell baseline, and the over-engineering lens?), Spec (does the code match what the originating issue/spec asked for?) and Correctness (how does it fail in the field, and does every new test actually witness its claim?). Runs the three reviews in parallel sub-agents, waits for all of them, and reports every finding side by side. It replaces the built-in `/code-review` in the implement lane. Use when the user wants a branch, PR, or work-in-progress diff checked against its spec, the repo's standards, and runtime failure.
---

Review of the diff between `HEAD` and a fixed point the user supplies — or of
the union of a list of landed shas (§ Sha-list mode) — along
three axes (it was two until #732; callers still saying "two-axis" mean this):

- **Standards** — does the code conform to this repo's documented coding standards?
- **Spec** — does the code faithfully implement the originating issue / spec?
- **Correctness** — how does it fail in the field, and does each new test witness what it claims?

The axes run as **parallel sub-agents** so they don't pollute each other's context, then this skill aggregates their findings.
In the implement lane the Gemini pass runs beside them in the same wave (`implement/SKILL.md` § Review); this skill spawns and aggregates the axes only.

The issue tracker should have been provided to you — run `/setup-matt-pocock-skills` if `docs/agents/issue-tracker.md` is missing.

## Process

### 1. Pin the fixed point, or take the sha list

**Which input is this?** Decide before anything else. A list of commits *to
review* — one sha or twenty — is sha-list mode (below), never a fixed point.
Take that branch first, because a single named commit reads as both and the two
answers differ: as a fixed point it means everything that landed *after* that
commit, as a one-element list it means that commit's own first-parent diff. A
list means the second, whatever its length, and a list of one is the shape a
caller reaches for first — after a single squash-merge.

Otherwise, whatever the user said is the fixed point — a commit SHA, branch name, tag, `HEAD~5`, etc. If they gave one, use it as-is and skip straight to capturing the diff command below.

If they didn't specify one, don't default to the local default branch — in a long-lived worktree it can sit far behind the remote, and a diff against it pulls in commits that were already squash-merged upstream, producing findings on code that isn't part of this change. Instead, resolve the fixed point fresh:

1. `git fetch origin` — if this fails (no network, no remote, auth error), say so explicitly to the user before continuing: "fetch failed, falling back to the local default branch — findings may include already-merged commits." Then use the local default branch as the fixed point and skip to capturing the diff command.
2. On a successful fetch, discover the remote's default branch — don't hard-code `main`: `git remote show origin | sed -n 's/.*HEAD branch: //p'` (or `git symbolic-ref refs/remotes/origin/HEAD` if already set).
3. Use `origin/<default>` (e.g. `origin/main`) as the fixed point.

Command sequence for the no-argument case:

```
git fetch origin
default=$(git remote show origin | sed -n 's/.*HEAD branch: //p')
fixed_point="origin/$default"
```

Capture the diff command once: `git diff <fixed-point>...HEAD` (three-dot, so the comparison is against the merge-base). Also note the list of commits via `git log <fixed-point>..HEAD --oneline`.

The diff *itself* is captured to a file in step 4, where the report directory and the issue number are both known; the command keeps its place in every prompt as the provenance record and the fallback.

Before going further, confirm the fixed point resolves (`git rev-parse <fixed-point>`) and the diff is non-empty. A bad ref or empty diff should fail here — not inside three parallel sub-agents.

#### Sha-list mode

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

The capture block is in § 4. Step 2 reads the spec off the named commits'
messages, and steps 3 to 5 do not know which mode produced the patch.

### 2. Identify the spec source

Look for the originating spec, in this order:

1. Issue references in the commit messages (`#123`, `Closes #45`, GitLab `!67`, etc.) — fetch via the workflow in `docs/agents/issue-tracker.md`.
2. A path the user passed as an argument.
3. A spec file under `docs/`, `specs/`, or `.scratch/` matching the branch name or feature.
4. If nothing is found, ask the user where the spec is. If they say there isn't one, the **Spec** sub-agent will skip and report "no spec available".

### 3. Identify the standards sources

Anything in the repo that documents how code should be written, such as `CODING_STANDARDS.md` or `CONTRIBUTING.md`.

**List them from the worktree, never from memory** (#1329). Briefs once
contradicted each other on whether `docs/agents/defect-classes.md` exists in
the same repo, because the caller asserted it. Step § 4 of this file has
`render-brief.py` run the existence check itself: it lists the standards files
present in the worktree, names `docs/agents/defect-classes.md` as a source only when it
exists there, and prints the three defect shapes inline when it does not. Those
shapes live in [`briefs/defect-shapes.md`](briefs/defect-shapes.md), one line
each, so a repo without the file is still checked for them; a prompt written
without the renderer does the same `ls` first and pastes that file.

On top of whatever the repo documents, the Standards axis always carries the **smell baseline** below — a fixed set of Fowler code smells (_Refactoring_, ch.3) that applies even when a repo documents nothing. Two rules bind it:

- **The repo overrides.** A documented repo standard always wins; where it endorses something the baseline would flag, suppress the smell.
- **Always a judgement call.** Each smell is a labelled heuristic ("possible Feature Envy"), never a hard violation — and, like any standard here, skip anything tooling already enforces.

Each smell reads *what it is* → *how to fix*; match it against the diff:

- **Mysterious Name** — a function, variable, or type whose name doesn't reveal what it does or holds. → rename it; if no honest name comes, the design's murky.
- **Duplicated Code** — the same logic shape appears in more than one hunk or file in the change. → extract the shared shape, call it from both.
- **Feature Envy** — a method that reaches into another object's data more than its own. → move the method onto the data it envies.
- **Data Clumps** — the same few fields or params keep travelling together (a type wanting to be born). → bundle them into one type, pass that.
- **Primitive Obsession** — a primitive or string standing in for a domain concept that deserves its own type. → give the concept its own small type.
- **Repeated Switches** — the same `switch`/`if`-cascade on the same type recurs across the change. → replace with polymorphism, or one map both sites share.
- **Shotgun Surgery** — one logical change forces scattered edits across many files in the diff. → gather what changes together into one module.
- **Divergent Change** — one file or module is edited for several unrelated reasons. → split so each module changes for one reason.
- **Speculative Generality** — abstraction, parameters, or hooks added for needs the spec doesn't have. → delete it; inline back until a real need shows.
- **Message Chains** — long `a.b().c().d()` navigation the caller shouldn't depend on. → hide the walk behind one method on the first object.
- **Middle Man** — a class or function that mostly just delegates onward. → cut it, call the real target direct.
- **Refused Bequest** — a subclass or implementer that ignores or overrides most of what it inherits. → drop the inheritance, use composition.
- **Restating Comment** — a comment that says what the code already says. → delete it; keep only what the code cannot say.

**The over-engineering lens.** On top of the smells, the Standards axis runs an over-engineering review — the sharpest depth on "is this well-built?". It hunts what to **delete**, not what to rename. Five tags, one line each — location, what to cut, what replaces it:

- `delete:` dead code, unused flexibility, speculative feature. → replacement: nothing.
- `stdlib:` a hand-rolled thing the standard library ships. → name the function.
- `native:` a dependency or code doing what the platform already does. → name the feature.
- `yagni:` an abstraction with one implementation, config nobody sets, a layer with one caller. → inline it until a second caller exists.
- `shrink:` same logic, fewer lines. → show the shorter form.

This lens **owns** the three smells above that are really over-engineering — Speculative Generality, Middle Man, Refused Bequest. Report each such cut **once**, under the over-engineering subsection (step 4), never twice. A single smoke test or `assert`-based self-check is the minimum, not bloat — never flag it as a cut.

**Every cut gets a sidecar line too** (#1021). An over-engineering cut is a
finding like any other — it escapes disposition when it lives in prose only.
Assign each cut a stable id in its own series — `OE1`, `OE2`, … — cite that id
beside the cut in the prose subsection, and give it a line in the same
`findings-standards-<n>.jsonl` sidecar as the rest of the Standards axis's
findings (§ 4 below), `axis` still `"standards"` and `severity` always
`"judgement"` — an over-engineering cut is not a documented repo standard, and
§ 3's own **Always a judgement call** rule already says nothing here can be
`hard`. The caller's disposition joins an `OE` id exactly as it joins an `S`,
`P`, or `C` one — nothing about the id format is axis-specific.

### 4. Spawn the three sub-agents in parallel

Run the usage gate first (*A rate-limited axis did not run*, below): exit 20
spawns nothing.

Spawn all three with the plain `Agent` tool, `subagent_type: diff-reviewer`, fire-and-return: no `name`, not background, no teammate messaging. This is what makes the result reach *you* as the agent's completion notification — even when you yourself are a subagent of some other caller. A named background teammate parks its report for `SendMessage`/`ListAgents` instead, and when you're a subagent nothing is polling for that: the report idles or lands nowhere.

Pass `model: opus` to all three. Review is Opus-tier and the user reads every line before merge, so a miss is caught downstream — do not let them inherit the session model.

The `diff-reviewer` agent definition (`flow/claude/agents/diff-reviewer.md`, installed at `~/.claude/agents/diff-reviewer.md` by `flow/install.sh`) carries the standing brief and points back at this file's § 3, so a prompt passes only what is specific to this diff. If `diff-reviewer` is not among the available agent types, run `bash flow/install.sh` and it will be; failing that, spawn without `subagent_type` and paste § 3 and the axis brief in full — the reviews still run, at the cost of the paste.

**Settled decisions.** This is the one home for the rule; every caller passes the list and points here rather than rewording it. Every prompt carries a settled-decisions list: what the owner already ruled on — at a grill, in the issue's `**Settled:**` comments, or in an earlier round — one line each. With nothing settled, say so — "settled decisions: none" — rather than dropping the line, so the reviewer knows the list is empty and not forgotten. A reviewer that re-raises a settled decision costs a round the fixer spends re-arguing it, and a reviewer with the issue in reach reads those comments itself before writing a finding.

**A "Settled decisions" block carries only what Chris or the controller ruled**
(#1400). A choice the worker made itself is named as the worker's and marked
flag-if-you-disagree (`--choice`) — never listed as settled, because settled
tells the reviewer not to look. A check the worker ran itself is handled the
same way: its result goes to the reviewer as a claim to re-run (`--claim`),
never as settled. A verification brief hands the worker's claimed dispositions
to the verifier as claims to check — never as settled, and never with the
outcome pre-assigned, because a verdict written into the brief is the verdict
that comes back.

**A reviewer does its own reading and running and spawns no nested subagent**,
because a nested agent reports to the top-level session instead of its spawner
and the work is lost; a task too large for one agent is reported as such and
stopped. **A brief that asks an agent to run solves, builds or test gates on
this box states the worker count and a wall-clock ceiling**, because three
reviewers each defaulting to 8 workers is 24 cores for one diff.

**A finding names the file and the intent, not the edit.** This is the one home for the rule; callers point here rather than reword it. Say where the problem is and what outcome is wrong; the fixer owns the file and picks the change. The observable: a finding never contains a command to run. A finding written as a patch to apply verbatim ("exactly these, nothing else", or a `git checkout <sha> -- <path>` the fixer is told to paste) turns one round into four — the fixer stops reading for the problem and starts applying the script, so a wrong script lands four times instead of being caught once.

Every prompt carries only the **diff, the commit list, the spec/standards sources, the settled decisions and the id prefix** — never this session's plan, reasoning, or messages. When this session authored the change, leaked rationale makes the reviewer read your *intent* instead of the code, recreating the same-context blindness the parallel sub-agents exist to remove. Feed the artifacts, not the thinking behind them.

The brief carries its own report path, `<dir>/review-<axis>-<n>.md` (`render-brief.py` writes it into the brief; append nothing to the prompt for it), `<axis>` being `standards`, `spec` or `correctness`, `<n>` the issue or PR number (§ 4, *`<n>` is always a number*). `/tmp` is wiped at every boot here and herdr workers never set `$CLAUDE_JOB_DIR`, so these reports — the only record of what each reviewer said — need a home that survives: `~/.cache/agent-reviews/<repo>/`. Never point the report at `./.scratch/` or anywhere under the repo — an untracked file there blocks `git worktree remove` (and so `ship`).

A finding whose failure cannot occur here is disputed under
`implement/SKILL.md` § Review's reachability bar, whatever its rating. Every
valid finding is fixed in the PR the review covers, as
`implement/SKILL.md` § Review, so a reviewer rates in its own axis's words
and no rating decides whether a finding is fixed.

**Alongside the prose, each reviewer also writes a sidecar** so counting a
finding stops needing an LLM pass over prose (#855, #854): "Also write
`<dir>/findings-<axis>-<n>.jsonl`, one JSON object per line, one line per
finding: `{"id": "<letter+ordinal>", "axis": "<axis>", "severity": "hard"
or "judgement", "file": "<path>", "title": "<short title>"}`; a correctness
line also carries `"rating": "CONFIRMED"` or `"PLAUSIBLE"` (#1230): the rating
the brief asks for decides how hard to look at a bug, and a verifier reads it
from the sidecar instead of from prose. `implement/fix-check.sh` refuses a
correctness line without one; the other axes have no rating field. Assign each
finding a stable id — the axis's first letter (`S` standards, `P` spec, `C`
correctness) plus a per-report ordinal, e.g. `S1`, `P2`, `C3`; an
over-engineering cut instead takes its own `OE1`, `OE2`, … series, still
under `axis: "standards"`. A wave's ids are bare; a second round continues them
(§ Running a second round).
Cite the same id in the prose report next to each finding, so a reader can join the
two. A partial write costs a re-run of the reviewer, not a silent loss:
`implement/fix-check.sh` refuses the PR on a line that is not a finding line with
an id, naming the file and line. Two readers may skip such a line.
`review_ledger.py` (`append`, `harvest`) skips one that is not a JSON object, or
that lacks `id`, `severity`, `file` or `title`, records it as skipped, and marks
that file's findings `unknown`. The research tally
`docs/research/tally_review_axes.py` skips one without a record. No cost
tracking: never add tokens or wall-clock to this line,
in the sidecar or the prose. Write the sidecar on every run, an empty file
when it found nothing, and then create the empty file
`<dir>/findings-<axis>-<n>.done`, the completion marker."

**Why the sidecar is written on a clean run too, and the completion marker**
(#1257, #1401): `implement/fix-check.sh` passes a PR only when every review
that ran left its sidecar beside its `findings-<axis>-<n>.done` marker, so a
clean round that left no file is refused at "PR up". A sidecar alone cannot
show the reviewer finished: an empty one is what a reviewer that crashed
before writing leaves behind, and a truncated one reads as a shorter list.
The marker is written by the reviewer once the sidecar is complete. The same
check refuses a review whose sidecar has no ledger row for the ticket (#1527):
the `append` below is what writes it, and a skip row does not count. The row
records the sha256 of the sidecar it read (`sidecar_sha256`, #1555), and the
check wants one matching the sidecar on disk: a wave that rewrote the sidecar
re-runs `append`, and a row from an earlier dispatch does not pass for it,
except when the new sidecar is byte-identical to the old (an empty one both
times). The safe direction stays: an absent sidecar is refused, because it
cannot be told from a reviewer that never ran, unless the ledger records
that review as skipped.

**Every review ends with `append`** (#1268; this is the one home for the rule,
and the `diff-reviewer` definition points here). Once its sidecar is
written, each axis reviewer runs, from any directory:

```
python3 ~/.agents/skills/multi-axis-code-review/review_ledger.py append --repo <repo> --ticket <n> --type <axis>
```

`<repo>` is the review cache's directory name (the `<repo>` of `<dir>`), `<n>`
the ticket, `<axis>` `standards`, `spec` or `correctness` (a `standards` append
also writes the `OE` findings' row). It writes the ledger row for that run,
cost read from the reviewer's subagent transcript up to that call. Its
findings' outcomes are `unknown` then, since no dispositions exist yet;
`review_ledger.py harvest` joins them from the dispositions sidecar, and the
controller runs it in the closing report
(`implement-spec/SKILL.md` § The closing report). It exits non-zero,
naming what is missing, when the findings sidecar is absent, and then writes
nothing. An axis whose subagent transcript cannot be attributed or has no usage
is still appended, its cost marked `unknown` with the reason (#1374); `report`
counts it beside the known costs, never as zero. A refusal is reported, never
skipped: the reviewer puts the command's stderr on the first line of its
summary, and the caller repeats it in its own report. An `append` that never
ran leaves a row only if a spec run's closing report runs `harvest` while the
sidecar still exists: that `harvest` writes one per axis sidecar, costed from
the reviewer's transcript (`unknown` when none can be attributed, never
zero), and rebuilds it on every later `harvest`. A sidecar is pruned after 13
days, and a review outside a spec run has no closing report, so that row is gone.

**The Standards reviewer also writes the rules it wanted** (#2422):
`<dir>/rules-wanted-<n>.jsonl`, one line per rule it looked for and did not
find, each with the hunk that prompted it. They are not findings: no
disposition and no ledger row. The prune never deletes one that holds a line. A
candidate becomes a standard only on its second occurrence
(`docs/agents/process-redesign.md`, the "7. Learn" row). No reader counts them
yet: caneff/second-brain-v2#175 adds it to the weekly retro.

**A witness check ends with one `append` per mutation** (#1270). The script
under *Isolation* below runs `review_ledger.py append --type witness-mutation`
(`call-site-mutation` for a call passed `--call-site`, `worker-mutation` for one passed
`--worker`) once per call, with `--status-file` (an `append` takes no hand-written
`--outcome`, #1969), reading the outcome its report wrote for that mutation and the wall clock
the script timed itself, before it removes them. The row
holds the outcome `red`, `green` or `unknown` and no tokens, which stay with the
correctness row. An `unknown` stays `unknown`. A refusal is reported like the
review's own: the script exits 4 and the reviewer puts the stderr on the first
line of its summary.

**`<n>` is always a number** (#2393): the issue number from step 2, else the
number of the PR under review (a repo numbers both from one sequence, so they
never collide). Never a branch name: `review_ledger.py` and the sidecar
filenames key on the number, and `render-brief.py` refuses anything else. With
neither an issue nor a PR, file the ticket first (`/file-ticket`).

**Expand `<dir>` yourself before writing the prompt**, and prune anything
untouched for 14 days, the same folder style and retention `job-run` gives
`~/.cache/agent-jobs` — this sidecar lives in the same directory as the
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
one time into `<dir>/diff-<n>.patch` and print its length; every axis prompt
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

**Sha-list mode captures the union** (§ 1). Run the `$dir` preamble above
first, in the same shell — same directory, same 14-day sweep — then this block instead of the
`git diff` one. § 1 has the semantics; what is specific to the block is the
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

If the completion notification comes back missing or empty, read that file before treating the report as absent.

**Render each axis's prompt; do not compose it** (#1216): hand-composed
briefs drift apart. One script holds the skeleton, and the three bullet lists
below are what it takes as inputs:

```
python3 ~/.agents/skills/multi-axis-code-review/render-brief.py --axis <axis> \
  --repo <repo> --worktree "$worktree" --ticket "$n" --base "$fixed_point" \
  --diff <the exact path the capture printed> --diff-command "<the capture's command>" \
  [--commit "<sha subject>"]... [--spec <path or pointer> | --no-spec] \
  [--ruling "<text>"]... [--choice "<text>"]... [--claim "<id>: <text>"]... \
  [--round <K> [--first-id <ordinal>]] \\
  [--workers <k>] [--ceiling <seconds>] [--test-command "<cmd>"] \\
  [--capture-stat "<the capture's printed stat line>"]
```

It reads the diff's line count from the file, prints the capture's stat line
under Inputs, refuses a spec or correctness axis that names neither `--spec` nor
`--no-spec`, lists the standards sources from
the worktree, pins one report name `review-<axis>-<n>.md` with the sidecar and
marker beside it, prints a ruling only under *Settled decisions*, a worker's own
choice only under its own flagged heading, and a claim only under *Claims to
check* — a heading that is absent when there are none. It writes no outcome of
its own. It states the worker count (default 1) and wall-clock ceiling (default
600 seconds) any solve, build or test run is held to, and that the reviewer
spawns no nested subagent; the correctness prompt also passes the worker count
to `witness-check.sh --slots` as workers x 3 axes (the cap on calls running at once) (#1855: only correctness runs
tests, so it takes the review's whole budget; the spec and standards briefs
carry no witness line). The correctness brief always tells the reviewer to run
only the test files its mutants target, unmutated, before mutating, never the narrowed or full suite
(#1856, #1928: the wave runs before the worker's seam, so no seam sha exists to
condition it on). Exit 2 means a bad input and nothing written.

It writes the brief to `<dir>/brief-<n>-<axis>.md` (`-2`, `-3` for a later wave
of the same ticket and axis: an earlier wave's brief is never overwritten) and
prints one line naming that path. **That line is the prompt: pass it to `Agent`
unedited**, never the brief's text and nothing appended to it, since the brief
already holds the report path, the sidecar and marker, the append step and the
limits (#1548). Two wording changes to a brief are two renders.

**Standards sub-agent prompt** — include:

- The captured diff — the exact path the block printed, not a pattern — and its line count, the diff command that produced it, and the commit list.
- The list of standards-source files you found in step 3, and the settled decisions. The smell baseline and the over-engineering lens are the agent definition's to read from § 3; paste them only in the no-definition fallback above.
- The brief: [`briefs/standards.md`](briefs/standards.md), which `render-brief.py` includes. Edit it there; never retype it into a prompt.

**Spec sub-agent prompt** — include:

- The captured diff — the exact path the block printed, not a pattern — and its line count, the diff command that produced it, and the commit list.
- The path or fetched contents of the spec, and the settled decisions.
- The brief: [`briefs/spec.md`](briefs/spec.md), which `render-brief.py` includes. Edit it there; never retype it into a prompt.

**Correctness sub-agent prompt** — include:

- The captured diff — the exact path the block printed, not a pattern — and its line count, the diff command that produced it, and the commit list.
- The path or fetched contents of the spec if there is one (so "behaviour the ticket did not ask for" has a referent), the test command the repo uses, and the settled decisions.
- The brief: [`briefs/correctness.md`](briefs/correctness.md), which `render-brief.py` includes. Edit it there; never retype it into a prompt.

**What the witness check costs, and what actually isolates it** (#939). The
check itself is the most valuable thing a review does. Neither line below runs it less.

*Where they live* (#1324). One home: `witness-check.sh --repo <repo>` puts
every throwaway worktree under `~/.cache/agent-reviews/<repo>/witness.XXXXXX/`,
beside the reports the same review writes, and removes it before exiting
(`--no-ledger`, which has no repo, outside a review, keeps `mktemp -d`). Not a
`/tmp` directory nothing names. The 14-day sweep above removes files, not
directories, so a root kept after exit 3 is removed by the prune described next.
Each run first prunes any `witness.*` directory in that repo's cache home
older than 7 days: what a killed run leaves behind (#1547). A reviewer or
worker never makes a copy of a repo in the cache by hand, whether `cp`,
`rsync` or a `mut*` or `scratch-*` directory: a witness lives where
`witness-check.sh` puts it, and nothing else sweeps a hand-made copy. A prune
that fails keeps the directory and says so. A hook or classifier may refuse
`git worktree remove --force`
on that path: `flow/claude/settings.json` has an autoMode allow entry added for
it, written without reproducing the original denial (#1324 could not be
reproduced from a worker session), so a reviewer that is still refused reports
the refusal verbatim and stops, never reaching the removal another way.

*Isolation.* `witness-check.sh` makes a throwaway `git worktree add --detach`
worktree per mutation and undoes it with `git worktree remove --force`: that is the one rule, the same in
`implement/briefs/fanout-worker.md` and `implement/SKILL.md` § Build, #1696.
`witness-check.sh` sets `CARGO_TARGET_DIR=<mutation worktree>/target` in each
witness, since the worktree isolates the tree and not cargo's build dir. **Never
`cp -a`**, or any other byte copy of the reviewed tree: a linked worktree's
`.git` is a *file holding a gitdir pointer*, not a directory, so a copy of one
still points at the original's gitdir and shares its index, HEAD and refs.
Reviews in this lane always run on a linked worktree, so the copy is not weaker
isolation — it is none: a `git rm --cached` inside the copy stages a deletion
in the real checkout's index. A worktree has its
own index and HEAD, so the same command cannot reach the checkout, and `git
clone --no-hardlinks` is the other safe answer. Sharing the object store also
costs no copy of the tracked tree. `HEAD` is
the revision the captured diff ends at, so the mutation lands on exactly the
code under review.

*One mutation per call* (#1708, #957). The mutations share nothing — each has its own
worktree, its own index and its own output file — so calls may run together, and a review
costs one covering-suite run of wall clock instead of one per mutated test. The caller starts
them: one `witness-check.sh` call per mutation, looped, or run concurrently
with `&` and `wait` inside one foreground Bash call, never `run_in_background`; the
script bounds how many run at once (*The bound*, below). Mind the Bash tool's 600 s ceiling:
the calls in one tool call must fit inside it, or each call goes in its own.

A call-site mutation (correctness brief, (e)) is one more call, one per protected entry
point, enumerated beside the constraint mutation it accompanies and passed `--call-site`. Each
gets its own id, its own worktree and its own output. No two mutations, call-site or
constraint, share an id: a repeated id on one ticket and round replaces that
row (`append` keys rows by id), so the earlier outcome is lost.

Two things must not be lost. **The message stays paired with its mutation**: reading the
message rather than the exit status is what catches defect class 3, and every output line is
tagged with the id that produced it. **An unreached mutation is `unknown`, not a pass**: a
worktree that failed to create, a replacement that did not land, a suite that never started,
a command that failed having printed nothing. Reported by name, never folded in with the
assertions that genuinely held — that is defect class 1, and it is the failure this whole
block is most exposed to.

There is **nothing to restore**: nothing is shared, and each worktree is
discarded whole. No step here reaches back into the checkout to undo
anything, and reintroducing one would be the `cp -a` defect by another route.

*The bound.* The box cap is 28 working agents machine-wide
(`flow/claude/OPERATIONS.md`: idle and done sessions do not count), counted
by `implement-spec/agents.py`'s `count_working_herdr_agents` through
[`witness_busy.py`](witness_busy.py). This axis is one of three
running in parallel and does not own the box, so it takes a third of the
headroom under that cap, capped at four: past that a CPU-bound covering suite
stops overlapping and starts contending. A busy box drives the bound to 1 —
the sequential check this replaces, slower but still run. So does a box whose
agents cannot be counted at all (no process table, no herdr listing): an
unreadable count is treated as a full machine, never as an idle one, which is
class 1 applied to the bound itself, and the run says so on stderr.
It never refuses: a witness check that declines because the machine is loaded
is worse than a slow one. The bound is enforced across calls: each call holds
one of that many `flock`ed slot files under
`~/.cache/agent-reviews/.witness-slots/` while it runs and waits for a free
one, so calls started side by side never exceed it. A waiting call counts
again every 5 s, so a queue formed on a busy box speeds up when the box frees.
`--slots <k>` lowers it. A `flock` that fails for any reason but contention
stops the call with an error rather than waiting.

The check is a script shipped with this skill,
[`witness-check.sh`](witness-check.sh); its header holds the full contract.
**No other runner may be used** (#1708): it is the only way to run a mutation.
No sourced file, no worktree of your own, no hand-made runner, no
hand-written ledger row. A guard that refuses a hand-rolled probe is correct
(#1906): report the refusal, never reach the probe another way. One call is
one mutation, given by flags:

```
bash ~/.agents/skills/multi-axis-code-review/witness-check.sh \
  --worktree <the worktree under review> --id <id> \
  --file <path in the tree> --old '<text, once>' --new '<its replacement>' \
  --test '<the command that runs only the covering suite>' \
  --repo <repo> --ticket <n> [--baseline-seconds <s>] [--slots <k>] \
  [--with-working-tree] [--call-site | --worker]
```

`--old` is replaced by `--new` once, literally: quotes, `$`, backslashes and
newlines are text, and `--new ''` deletes. `--old` must occur exactly once in
the file at `HEAD`; a count of zero or two is refused with the count, before
anything runs, and writes no row. Give enough surrounding text to match one
place. `--file` is relative to the tree and tracked at `HEAD`, the revision
the captured diff ends at (commit first: an uncommitted edit is not in the
witness; `--with-working-tree` builds the witness from the tree as it stands
instead, for a fan-out sub-worker that cannot commit, and counts `--old` in
the working file). A mutation that is already a unified diff goes in as
`--patch <file>` instead of `--file/--old/--new` (`mutation-audit/witness.sh`
is that wrapper). `--test` runs from the witness's top level under `bash -o
pipefail -c`; the script puts the mutation in, then runs it, and writes the
covering command's own exit status down as the outcome. A command that fails
having printed nothing (`grep -q`, `cmp -s`) reads `unknown`, so make it
print. `--call-site` and `--worker` are not both. To run several mutations,
loop in your shell over calls to the script, never a loop that does the
mutating itself:

```
for spec in ...; do bash ~/.agents/skills/multi-axis-code-review/witness-check.sh ... ; done
```

*The time limit* (#1854). One mutant that hangs must not stall the review (a
4739 s mutant once cost 88 minutes). Pass `--baseline-seconds <s>`, the
unmutated run's own time of the target files; the header holds the rest (the
3x rule, the 240 s default, `red (timeout)`).

`--repo` and `--ticket` are the ledger's, as in § 4's append line; `--no-ledger`
replaces them only outside a review. `--call-site` types the row a call-site
mutation.
Exit 0 means the mutation ran and was reported — `<id>: red` with its own message,
`<id>: HOLLOW`, or `<id>: unknown` — so read the output, not the status; the header lists
the other exit codes.

*What a call costs* (#1708). Every call makes its own worktree and setup rather than reusing
a shared one: a tree an earlier mutation edited could leak into the next, which is class 3.
Measured at #1708 on this repo (923 tracked files, a `uv.lock`): 0.35 s per
call on an idle box and 0.75 s under review load, worktree, link and sync
together, so the setup is noise beside any covering suite.

Each witness gets the setup a fresh worktree lacks (#1219), which the script's
header states: no Python bytecode, no `__pycache__`, and a link to the
`node_modules` Node would find from the reviewed tree: the nearest one walking up
from its top level, else the primary checkout's (#1969). A tree whose `package.json`
declares dependencies and has none anywhere leaves every mutation `unknown`. The
covering command runs under `pipefail`, so a pipe through `tail` or `grep` still
reports the test's own exit status. A tree whose HEAD has a `uv.lock` gets `uv sync
--frozen` run in each witness, so every witness has its own `.venv`; one
with no `uv.lock` leaves `.venv` unset and the run says so (#1528). The
reviewed tree's `.venv` is never symlinked in: an editable install there
imports the reviewed tree's code, so the suite would test the wrong tree.
Other ignored dependency directories (`vendor`) are not set up. A Cargo
`target/` is not shared either: a fresh
worktree has no `target/`, so each witness builds into its own.

`git worktree remove`, never `rm -rf`: a directory deleted out from under the
registration leaves a stale entry that stalls the next `worktree remove` and
any later `merge-cleanup` on this repo.

*Scope.* Re-run the suite that covers the mutated test — the file it lives in,
run the way the repo's gate runs that file (here `tests/all.sh`: `bash
<name>.test.sh`, `uv run --locked pytest <name>_test.py`) — not the whole
gate. `bash tests/all.sh` runs every suite in the repo, so a diff adding five tests would pay it five times inside one
axis, while the covering suite finishes in seconds. The whole gate belongs to
the worker's own pre-report gate, where it already runs once. The same holds
before mutating (#1856, #1928): run only the files the planned mutants target,
unmutated, to confirm they start green, never the narrowed or full suite. The
worker's seam run comes after the wave, so it is never the reason to skip a rerun
of those files.

If the spec is missing, skip the Spec sub-agent and note this in the final report. The Correctness sub-agent still runs: render it with `--no-spec`, which puts `Spec: no spec available` under its Inputs, so its part (b) reports that instead of judging scope.

**A rate-limited axis did not run** (#1325). An axis whose completion carries an
HTTP 429 or a usage-limit message is `## <Axis> — NOT RUN (rate limit, resets
<time from the message>)`, never "no findings": a limit-killed reviewer leaves
no sidecar and no `.done` marker, and `implement/fix-check.sh` refuses that as a
reviewer that never ran. When every axis fails that way, no round happened:
report the reset time to the controller and stop the lane there, with the work
committed and pushed to its branch — never go idle with an unpushed commit and
no word. A controller named `drain` is no session, so the report goes into the
pane and the worker's final line names the reset time. A usage check runs
before the axes spawn (#1436):
`python3 ~/.agents/skills/multi-axis-code-review/claude-usage-gate.py` reads
the `rate_limits` cache the status line writes on each render
(`flow/ccstatusline-table/helpers/claude-usage.py`), since the plan's usage is
readable only from the status line's own session JSON, never from a script, and
reading it through the OAuth endpoint is barred. Exit 0: spawn. Exit 20 (a
window at or above the gate's `BLOCK_PERCENT`): spawn no axis, and treat it as
every axis failing the way above — the line's reset time is the report's, the
work stays pushed, and the lane stops. Exit 30 is unknown, not headroom, and
its line names the cause (no cache, older than the helper's `CACHE_TTL`, a
malformed or already-reset window): spawn, and say in the report that usage was
unread; the 429 path above is what covers a limit hit mid-round. The cache is
account-wide, so any live session's status line feeds it.

**Wait for every axis.** Each reviewer ends with a completion notification; do nothing with the round until every one you spawned has arrived. Never send a reviewer a "report now" or "wrap up" message — a reviewer hurried mid-pass returns what it has and its unread work is the round's biggest cost (agent-skills #732: eight finder reports, none read). Only when an axis's notification has arrived empty *and* its fallback file is absent do you report that axis in step 5 as `## Standards — NO REPORT RECEIVED` (or `## Spec — …`, `## Correctness — …`); a reviewer that is merely slow is waited on, not replaced.

### Running a second round

A second round is a review of the same ticket after the first one finished:
an axis that was wrongly skipped on landed commits, or a re-read after a large
fix. Render each axis's brief with `--round 2`
(`--round 3` for a third) and give the `Agent` call a description containing
`round 2`, which is what `review_ledger.py` reads to attribute the run's cost to
its round. Name nothing by hand:

- **Files.** The report, sidecar and marker take the `-r2` suffix:
  `review-<axis>-<n>-r2.md`, `findings-<axis>-<n>-r2.jsonl`,
  `findings-<axis>-<n>-r2.done`. The ledger line in the brief is
  `review_ledger.py append ... --type <axis> --round 2`, so run it as printed.
- **Ids continue** (Chris, #1549). Round 1 ending at `S11` starts round 2
  at `S12`; it never restarts at `S1`, since a disposition or a ledger row
  finds its finding by id and two findings with one id on one ticket are
  confused. The renderer reads the earlier rounds' sidecars and puts each
  series' first id (`S` and `OE`, `P`, `C`) in the brief. It refuses an earlier
  round whose sidecar or marker is missing or holds a line with no id, never
  reading it as "start at 1"; `--first-id S12 --first-id OE3` states every
  series then.
- **Dispositions** go in the same `dispositions-<n>.jsonl`, one line per id,
  the ids being unique across rounds.
- **The ledger needs nothing else.** A `-r2` sidecar with continued ids lands as
  a `round: 2` row (`review_ledger_round_test.py`, the #1448 case), so `harvest` and
  `append --round 2` both join it to the dispositions file.

### 5. Aggregate

Present the reports under `## Standards`, `## Spec` and `## Correctness` headings, verbatim or lightly cleaned. Every finding every axis returned is in the aggregate — none is dropped as minor, duplicate, or already known; the caller disposes of findings, this skill only collects them. Do **not** merge or rerank findings — the axes are deliberately separate (see _Why separate axes_).

Each finding carries the stable id its sidecar gave it (`S1`, `P2`, `C3`).
The worker's dispositions and the PR body's
Decisions made section cite that id rather than restating the finding
in its own prose; that's what makes the disposition sidecar joinable
without a reading pass (#855).

End with a one-line summary: total findings per axis, and the worst issue _within each axis_ (if any). Don't pick a single winner across axes — that's the reranking the separation exists to prevent.

## Why separate axes

A change can pass one axis and fail another:

- Code that follows every standard but implements the wrong thing → **Standards pass, Spec fail.**
- Code that does exactly what the issue asked but breaks the project's conventions → **Spec pass, Standards fail.**
- Code that matches the ticket and the conventions and deletes the wrong branch when stdin is a pipe → **Standards and Spec pass, Correctness fail.**

Reporting them separately stops one axis from masking another. On agent-skills #731 the standards and spec axes found the rule and ticket findings, and every runtime finding (the prompt lost under a pipe, the ahead count that was noise, the unrecorded `branch -D`) came from failure-scenario reading.

This is also the one home for why the built-in `/code-review` is not in the implement lane (#732, measured on that 250-line diff): at medium effort it forked eight finder agents for 80k output and 9.2M cached tokens and returned before reading them; one opus standards axis cost 9.4k output and 0.68M cached. `/code-review low` (3.4k / 70k, one finding) stays available when the owner asks for it.
