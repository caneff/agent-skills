# The closing check: the seam, and what it cannot see

The policy is `implement-spec/references/finish.md` § The closing check;
`implement-spec/closing_ticket.py` generates the section for the spec's
integration PR, or for the only slice of a one-slice spec. This file is the
declaration grammar and the evidence.

## The declaration

A repo states its end-to-end seam in `AGENTS.md`:

```
## End-to-end seam

- **Seam**: `npm run test:e2e` over the headless solver bundle
- **Blind to**: the live editor — grid rendering at 4x4 and 6x6
```

A value may wrap onto continuation lines indented deeper than its item, as a
Markdown list item does; they are joined onto it with single spaces (#1243).
Under a list item, a blank line followed by a deeper-indented paragraph does
not end it, as in a loose list item (#1406); under a key line with no list
marker, a blank line ends the value, since an indented block after it is
code. The value ends at a heading, a fence, a key line (nested or not), or
the first line at the item's own indent or shallower. Reading only
the first line would state a partial blind spot as the whole one; reading
past these would pad it with text the author never wrote there.

Both keys are required, and a value of nothing but emphasis markers is
refused as naming nothing: `- **Seam**:**` reads as the value `**` (#1104).
A third key, `- **Narrowed**: \`bash tests/all.sh --changed origin/main\``,
is optional and is not part of the closing check: it names the per-change
command every `/implement` run of one change uses, in place of the full seam
(#1593). The first backtick span of the value is the command, and of the
`Seam` value when no `Narrowed` line is declared;
`implement/selector_check.py command` reads both with this same reader, so
the wrapping and fence rules above apply. A repo with no `Narrowed` line runs
its `Seam` per change and gets no selector comment on its merges.
A fourth key, `- **Listing**: `node changed-tests.mjs origin/main --list``,
is the command the gating run uses to list what the narrowed command selects
(first backtick span, same reader), run as declared but for a `--changed <ref>`,
which `--base` rewrites as in `Narrowed`. It must run no test. Without it the
run appends `--list` to the narrowed command, and only to one plain command:
one holding none of `;`, `&`, `|`, `<`, `>`, `(`, `)` and `#`, quoted or not,
so a redirection counts too. Any other `Narrowed` line runs nothing to list and
is recorded `not checked` (#2240).
A further optional key, `- **Slice**: \`npm test && npm run lint\`` (#2601),
declares a repo's slice scope: the one command line a PR into `spec-<p>`
runs, every scope run in it, so one backtick span; a value with several
spans is refused, not cut to the first. `implement/selector_check.py
command --slice` prints it, `--base` rewriting a `--changed <ref>` in it as in
`Narrowed`. `drain` lists and runs it for a slice as it does a `Narrowed` line,
the `Listing` line first. With no `Slice` line `--slice` prints the ordinary
command, and a line that names no command is a refusal (exit 1), never "no
scope".
`selector_check.py slice --rev <rev>` exits 0 printing `declared` for a usable
line, and 1 otherwise. A declared `CI` outranks the key. Adding or
rewording the line in a PR makes the merge's `seam-section` check read
`differs`.
A further optional key, `- **CI**: runs the seam on PRs into spec-<p>` (#2277),
declares that the repo's CI runs its seam on every PR into a spec's integration
branch, so a slice's gate is green CI and not a local run
(`implement/references/slice.md` § A slice). It also covers the spec's
integration PR into the default branch (#3282): the closing check then asks for
the new end-to-end test and the per-change command only, names CI on that PR as
the full run, and `drain` merges that PR on CI only when its head has at least
one check (`implement/references/merge-seam.md`); with none it runs the
seam. The value is exactly that sentence, `<p>` literal, compared with whitespace, case and a trailing
period ignored; `implement/selector_check.py ci` reads it with this same
reader. A line that says anything else, an empty one, one in a fence, no seam
section or none at all is "not declared", never "declared": the repo keeps the
local suite run. Adding, removing or rewording the line in a PR makes the
merge's `seam-section` check read `differs`.
A further optional key, `- **Advisory checks**: `fuzz`` (#2888), names the
PR checks that never gate a merge: the leading backticked spans, each a check
run's name (the job name) or a commit status's context, matched exactly.
`implement/pr_settle.py`, which `drain` and `/implement`'s merge both use,
reads it from `AGENTS.md` on the PR's base branch, so a PR cannot excuse its
own checks. A named check is not waited on and not a failed check, an UNSTABLE
from named checks alone merges as CLEAN does, a red one is named in a PR
comment at the merge, and it does not count as CI having registered. A line
naming nothing in backticks, or an `AGENTS.md` that cannot be read, makes no
check advisory and says so on stderr.
Two more optional keys serve `drain`'s post-merge step (#1726) and are not
part of the closing check:
`- **Deploy**: `node deploy.mjs --since {before}``, the command `drain` runs
(and `/implement`'s merge, through `selector_check.py deploy`, #2296)
from the primary checkout after each merge it makes, `{before}` being the
default branch's sha just before the merge (read from main after the merge,
first backtick span, same reader); and `- **Owed marker**: `Still owed, by
eye:``, any number of backticked line starts leading the value (prose after them is ignored), which with the default `owed:`
pick the deploy's output lines carried into `drain`'s end report (matched at the start of a line, case ignored; as with every key, a second line of the same key replaces the first, so list several markers on one line). A repo with no
`Deploy` line runs no deploy. A `Deploy` line that names no command, or a section
that cannot be read, is a refusal and stops the drain, never "no deploy".
Two more optional keys serve `drain`'s visual check before a merge (#2087). `- **Visual**: `node shots.mjs --out {out}``
is the screenshot command (first backtick span); it must name `{out}`, the
directory it writes images to, one file per surface and theme, with the same
names on every run. `- **Visual paths**: `solve.html`, `css/*.css`` lists
the globs (the leading backticked spans; `fnmatch`, so `*` crosses `/`) that
make a PR visual when its diff matches one. `drain` runs the command on
current main and on the PR merged into it and has a headless judge compare
each pair. A `Visual` line with no `Visual paths` line, or the reverse, or one
that names no command or no `{out}`, is a refusal that hands the PR to Chris,
never "no visual check". A repo with no `Visual` line has none, and drain's
report says so.
Which keys the merge's `seam-section` check compares (`implement/seam_gate.py` `gate_text`)
is stated by the two paragraphs below and nowhere else.
`implement/seam_keys_test.py` reads them and fails on a key any module reads
from the section that is in neither, so a new key is added to one.

Gate text: `Seam`, `Narrowed`, `Slice`, `CI`.

Not gate text: `Blind to`, `Listing`, `Deploy`, `Owed marker`, `Visual`,
`Visual paths`, `Advisory checks`.

An **extra run** (`implement/references/review.md` § Review step 3) is no key:
it is a
paragraph or list item of the section that says `extra run` and names its
command whole in backticks, outside a fence. "no extra run" names none. Its
trigger is prose. `drain` (#2211) asks its judge only about a section with such
a block, and runs only a command such a block holds, whether the judge names it
or the PR body's `Extra run at:` line does, so an extra run worded otherwise is
one `drain` never runs.

A repo that declares nothing is not a repo with no seam: the finish worker
passes what it finds as `--seam` and `--blind-to` (`finish.md` § The closing
check). For a one-slice spec `drain` passes neither, and hands the slice to
Chris.

**The declaration outranks a flag.** A flag fills only what the declaration
omits, and where both are present and differ the generator refuses, naming
both, so an inferred value never silently replaces the repo's own. A wrong
declaration is fixed in the repo's file.

Where the declaration belongs is the repo's own `AGENTS.md`, so the answer
sits where every later reader of that repo — not only this run — will find
it.

## Why a seam with no blind spot is refused

On #781's spec run the spec's separate final ticket said "write one
end-to-end test over the whole spec's acceptance criteria", named no seam, and
the worker stopped and asked. Naming one would not have been enough either.
The seam that existed was the headless solver bundle, and it had **already
diverged from the live editor inside that same spec**: `#367`'s no-ring header
verified green headless and broke 4×4 and 6×6 in the real app.

So the generator refuses a seam with no stated blind spot. A worker told only
where to drive the spec reads a green run as coverage; a worker told what the
seam cannot see knows what its green run does not mean.

## A worked blind spot

This repo's own declaration is `AGENTS.md` § End-to-end seam, the canonical
copy, kept there so a seam change is one edit, not two. The sharpest
instance in it is a worker spinning on identical no-op tool calls — healthy
on every signal the suite can check, and an hour gone before a human
noticed.

A blind spot reads like that: not "the tests are incomplete", but the class of
failure the seam structurally cannot witness.

## One open of the real thing

Where the spec puts a user-visible surface beyond the seam's reach, the
closing check says so and its acceptance carries one open of the shipping
surface per surface. This is the end-of-spec form of the standing rule that a
ruling about runtime behaviour is checked against the thing that ships, not
against a proxy for it.

## The range, and the sha list it replaced

The spec-level review reads `origin/<default>...spec-<n>`, the spec's
integration branch against the default branch (#1461). That range is the
review's own because the integration branch holds the spec's slices and
merges of `<default>`, nothing else, and three-dot compares against the
merge-base, so `<default>`'s own commits stay out.

Before #1461, slices landed on `main` one by one, and the range a reader
would reach for there — on #781, the spec's first slice to `origin/main` —
held the spec's three squash commits and ~17 unrelated commits from other
sessions. The closing check therefore carried the run file's merge shas as a
list, and a procedure that built a comparison out of them: a detached
worktree at the first sha, the rest cherry-picked on, the review against
`<first>~1`, and one run per sha where a cherry-pick conflicted. The
integration branch removed the problem that procedure solved, so the
generator no longer writes it.

A one-slice spec has no integration branch (ruling 3a of #1457): its slice
lands on the default branch with its own review wave. `--one-slice` makes a
section for that slice's body that keeps the seam, the blind spot and the
surfaces and names no spec-level review. It is not a refusal, because a
refusal would leave every one-slice spec with no closing check at all.
