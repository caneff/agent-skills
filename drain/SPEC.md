# A spec parent

The contract's spec-parent rule, read when a spec anchors a bundle or a stopped drain left one
in progress (`drain/CONTRACT.md`).

**What anchors.** The frontier's `spec` bucket holds the parents `implement-dispatch --spec <n>
--branch-only` accepts (`ready-for-agent`, not claimed, not blocked), so only they anchor: a
spec without the ready label, or one a session already runs, leaves its slices unbuilt, as a
slice is never picked as a lone ticket. A spec with no unblocked slice on the frontier never
anchors: it is a `passed over:` line naming its blocked slices and their blockers (#1974). So
does a spec with any open slice labelled `ready-for-human` or `needs-info`, blocked or not and
with or without `ready-for-agent` (`--anchor` on it included): `passed over: #<spec> slice #<n>
is <label>` (#2006, #2333). A spec with a blocked slice that waits on a slice of another spec,
merged into that spec's `spec-<m>` branch and not yet on main, anchors only after spec #<m>:
#<m> is anchored first when it is startable, else the spec is a `passed over:` line naming #<m>
and its branch (#2166). `--anchor` on a spec that waits on an upstream spec is refused, and a
wanted anchor whose dispatch exits 75 or is lost stops the drain rather than building another
ticket (#2301). When nothing else is startable, a `waiting:` line names each spec whose slices
are ready but which `drain` cannot start.

**What drain does with it** (`drain_spec.py`, ADR 0010). It leaves its `drain anchor:` note, has
`implement-dispatch --spec <n> --branch-only` make or reuse the integration branch `spec-<n>`,
and claims the spec under the claim lock. The spec itself is never a bundle: no session is
started for it. Each slice is an ordinary bundle of one ticket with no chooser, worked one at a
time, lowest ready number first, and counted toward `--once` and `--max` like any ticket. Its
worker's base is `spec-<n>`, which `implement-dispatch` reads off its parent.

**What differs for a slice's PR.**

- Its base must be `spec-<n>`. One opened into any other branch is a failed build, never merged.
- Its body is the record, since GitHub lists no closing reference on a PR into another branch:
  it needs a bare `Closes #<slice>` line and one valid `Door:` value. A PR without them is a
  failed build. The door holds nothing here: the integration PR carries it (#2503).
- The per-change command is a slice's (`selector_check.py command --slice`), run on the PR
  merged into `origin/spec-<n>` and diffed against it. Under a declared `Slice` scope that
  command is the whole run, with no `selector:` comment and no extra run (#2601). In a repo that
  declares its CI runs the seam, a head with at least one check merges on its checks, with no run
  here (#2277).
- Nothing deploys: the merge is not on main.

**A slice has landed** when a PR merged into `spec-<n>` closes it, or its ticket is closed. A
landed slice's ticket stays open and `in-progress` until the integration PR closes it.

**What stops a spec.** After each slice, drain reads the spec again. While an unlanded slice is
`ready-for-human` or `needs-info`, claimed by another session, or worked by this drain and not
landed (its PR deferred), no other slice is started. A slice that is `ready-for-agent` and
unblocked starts; any other does not. A slice that fails, or whose worker ends on a question, is
handed to Chris as any ticket is, and so holds its spec; the spec stays drain's. A spec with
nothing to start is a `spec: #<n> <why>` line, and is looked at again after each later bundle.
When every slice has landed the line is `spec: #<n> every slice has landed: ready for its
finish`; drain does not run the finish. The summary's `specs:` list gives where each spec stands.

**A drain that stops mid-spec** leaves the spec `in-progress` with its anchor note. The next
drain takes it up first (`--anchor <n>` on it says `resuming:`): a slice left in flight is
resumed, else the next unlanded one starts. A slice in progress is never resumed on its own.

**A one-slice spec** has no integration branch. Its slice is built as a plain ticket into the
default branch, with its own review wave, and drain first posts the closing check
(`closing_ticket.py --one-slice`) as a comment on it. Its PR must close the spec too. A repo that
declares no seam hands the slice to Chris.
