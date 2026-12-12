#!/usr/bin/env python3
"""`drain.py [--repo <path>] [--once] [--max <n>] [--bundle-max <k>]
[--anchor <n>]`: work the `ready-for-agent` queue unattended, serially, one PR
at a time.

The **anchor** is the oldest unblocked ready ticket (`implement-spec/frontier.py`)
or clear spec parent, whichever has the lower number, or, for the first bundle
drain picks, the ticket or spec `--anchor <n>` names (refused unless `<n>` is
open, ready, unblocked and without a kept workspace; a resumed bundle goes
first and the anchor waits for the next pick). Tickets numbered
below the anchor never join its bundle, because the worker's branch and herdr
agent are named for the lowest ticket of a bundle.

`drain` leaves a `drain anchor:` comment on it, has one headless one-turn
`claude -p` session choose the **bundle** (the other unblocked ready tickets it
would naturally fix in the same PR, at most `--bundle-max` in all; the anchor
alone, with a `drain chooser:` comment saying why, when the session fails),
records the choice in a `drain bundle: <tickets> (of <k> candidates)` comment,
singles included, and starts the bundle through `implement-dispatch`, the one
dispatch path: claim, worktree, an interactive worker in a herdr pane named
`<repo-short>-<anchor>` that shows in `herdr agent list` (#1415). A dispatch
refused at a cap (the box's session cap or the repo's declared worker cap,
#2152, #2212) is waited out: a `waiting:` line, then the dispatch again once
`implement-dispatch --await-slot` returns. A headless build cannot wait on its
reviewers, which is an exit in `-p` mode, so the worker is an ordinary
interactive one and `drain` waits for it: its PR appears and its pane goes idle,
under a three-hour wall clock. A worker that sits idle or blocked with no PR for
half an hour has stalled (the ticket's own evidence of a healthy wait on a
reviewer is 22 minutes), unless it is idle beside live work of its own, which
restarts the half hour: a `job-run` job (#1715), or a Bash tool background shell
at most 10 minutes old (#2350). A worker idle with no PR past it,
plain or spec run, is prompted once through herdr (a `resumed:` line) and gets
the half hour again; idle again is a failed build with no second nudge (#1710,
#2151). A resume prompt that fails counts as that one try. A blocked one is not
resumed or nudged: it is handed over once the grace has passed. `drain` does no directory or closure
grouping.

A **spec parent** is a bundle of its own (#1477). The frontier's `spec` bucket
holds the parents `implement-dispatch --spec` accepts (`ready-for-agent`, not
claimed, not blocked), so only they anchor: a spec without the ready label, or
one a session already runs, leaves its slices unbuilt, as a slice never is built as
a lone ticket. `drain` starts it with `implement-dispatch --spec <n>` (that
command's own slot default) and no chooser, since the spec's slices are its
bundle. A spec with no unblocked slice on the frontier (none at all, or every one blocked, a
blocker in another repo included) never anchors: it is a `passed over:` line naming its blocked
slices and their blockers, since its run would open with nothing to build and end idle with no
PR (#1974). So does a spec with any open slice labelled `ready-for-human` or `needs-info`,
blocked or not and with or without `ready-for-agent` (`--anchor` on it included). A
`ready-for-human` slice's PR needs Chris's merge and `drain` has no controller session to hand
it to, so the run would idle and be handed to Chris as a failed build (#2006). A `needs-info`
slice is never dispatched, so the run's integration PR would close it unbuilt (#2333). Either is
a `passed over: #<spec> slice #<n> is <label>` line (`slices #<n>, #<m> are <label>` for several,
the two labels joined by `; `). Waiting on Chris would hold the serial queue on a person. A spec with a blocked slice that waits on a slice of another spec,
merged into that spec's `spec-<m>` branch and not yet on main, anchors only after spec #<m>:
#<m> is anchored first when it is startable, else the spec is a `passed over:` line naming #<m>
and its branch, since nothing else lands that blocker (#2166). When nothing else is startable, a
`waiting:` line names each spec whose slices are ready but which `drain` cannot start. The spec
run is the worker: pane `<repo-short>-spec-<n>`, workspace and branch
`spec-<n>`, and it drives its slices itself (`implement-spec/SKILL.md`). Its
stop is the integration PR up and the pane idle, and the wait differs in two
ways: the half-hour idle grace does not run while a slice worker is `working` or idle beside
live work in its workspace, the one resume also prompts each idle slice worker with no PR (#2350),
the wall clock is twelve hours (`SPEC_WALL_CLOCK_SECONDS`), and the PR must
close the spec and may close any number of its slices (a ticket whose parent is
the spec), with no `--bundle-max` cap, since the spec's size is its own. A
failed spec run is handed to Chris with the spec, its claimed slices and every
pane of theirs closed. A spec with one slice has no integration branch and no
`spec-<n>` PR: its run lands the slice itself, and `drain` reports the spec as
landed with no PR, its own PR check never having run.
A spec run is waited on with the slices it claims, and a spec closed with no
PR is recorded with them, each counted toward `--max`; a slice still claimed
when its spec closes is a failed build, handed to Chris with its pane closed
(#2302). `--anchor` on a spec that waits on an upstream spec is refused, and a
wanted anchor whose dispatch exits 75 or is lost stops the drain rather than
building another ticket (#2301).
`--max` stops the loop after that many tickets (a bundle counts all of its
tickets); `--once` stops after one bundle.

A PR whose body does not call its door two-way (`pr_settle.door_refusal`, #2424)
is not merged: once the checks below pass it is handed to Chris with that
reason and the merge, deploy and cleanup lines, with no retry. Nothing failed,
so it ends a run of failures, as a merge does.

Then it checks (the PR is not draft, CLEAN once `implement/pr_settle.py` has
waited out UNKNOWN and running checks (#1526), closes the anchor within the
bundle cap, and the repo's per-change command passes on the PR merged into
current main), squash-merges, runs `merge-cleanup` (which closes the worker's
pane), and returns any ticket the worker claimed but the PR did not close to
the queue. The per-change command is what `implement/selector_check.py
command` reads from current main's `AGENTS.md` § End-to-end seam, never the
merged tree's, so a PR that edits that section does not choose its own gate:
its `Narrowed` command, else its `Seam` (#1597). It runs on every merge
but one the worker's green run already covered: the PR body's `Seam run at:
<sha>` line names the head, current main is in that head, and the seam
section is unchanged and declares a command. That merge skips the run with a
`seam rerun skipped:` comment on the PR, the lane's merge step's #1616 skip
(#1949). A main that moved by the fetch before the merge is checked again. A
run that happens has `TESTS_JOBS` at most `SEAM_JOBS`, and a repo that
declares a `Narrowed` line gets that run's listing, or `not checked` with
nothing run where the section names no command that only lists (#2240), as one
`selector:` comment on the PR, posted before the command, as the lane's merge
step does (#1593).
A section that declares no command merges nothing. No full seam runs in
drain: the nightly backstop (`backstop/`) is the only full run.
A section that names an **extra run** (#2211;
`implement-spec/references/closing-ticket.md` words one) also gets one headless
`claude -p` call saying which the PR's diff triggers, read from current main's
section; a command the PR body's `Extra run at:` lines name is owed besides.
Each one owed runs on the PR merged into main, after the per-change command or
its skip, and is named in an `extra run passed:` comment, unless the skip
covers it and the body's line vouches for it (`selector_check.py extra-ran`,
#2066): then the skip comment names it. A red one is a failed build and a
`DEFER_EXIT` one defers the PR, as the per-change run's do. A judge that
fails, times out or answers unreadably, or names a command no extra-run block
holds, hands the PR to Chris at once, never merges it.
A run that exits `DEFER_EXIT` (75, the code `drain/SKILL.md` § The seam's
exit codes reserves for repos) defers the PR rather than failing it (#2035):
the PR, its worker and its claims stay as they are, one `deferred: <the
command's last output line>` comment on the PR is posted or edited to match,
`bundle ended: <tickets>  deferred: <line>` goes to the progress file, and
the loop moves on. A deferral is no failure and counts toward neither `--max`
nor `--once`. After each later bundle that ends any other way, every deferred
PR is resumed and checked again; one still deferred when the drain ends is
listed under `deferred:` in the summary, and the next drain resumes it as it
resumes any anchored ticket. A drain that ends on a reached limit (`--once`,
`--max`) leaves its deferred PRs to the next drain without that retry, and a
deferred PR merged or closed by hand before the summary is dropped from it.
A merge that would change the lane's own scripts under a live run is deferred the same way
(#2426): `implement/run_hold.py` answers for a PR of this skills repo that touches
the machinery paths (`run_hold.MACHINERY`), while another drain or a spec run is alive. drain holds a lock for as long as it runs, so it counts for
everyone else's merges, never its own.
A repo that declares a `Visual` command and `Visual paths` in that section (#2087; grammar in
`implement-spec/references/closing-ticket.md`, read from current main, never the PR's tree)
gets a visual check after the seam is green and before the merge, on a PR whose diff touches
one of those paths. `drain` runs the command on current main and on the PR merged into it, each
in a scratch worktree, and pairs the images by file name: a repo's command renders each
surface in every theme it declares, so a pair is one surface in one theme. One headless
`claude -p` call (the chooser's mechanism and mode; `visual.py` has the prompt and the
reading) gets each pair's two paths, the closed tickets' text and the PR's "What changed",
and answers a verdict per pair. Every pair `pass` merges. Anything else hands the PR to Chris
at once, with no retry and nothing sent to the worker: the `handed to Chris:` reason carries
the judge's lines and the directories holding the base and head images
(`<log dir>/visual/<branch>/{base,head}`, the same file names in each). A pair the judge left
unanswered or answered unreadably, a surface only one side rendered, a command that failed or
wrote no image, a judge that failed or timed out, a declaration that cannot be read, a ticket
that cannot be read and verdicts that cannot be posted are all handed over the same way, never
merged. The verdicts go on the PR as one `visual check:` comment and into the progress file as
`visual #<n>: <name>: <verdict>; ...`. A repo with no `Visual` line, or a PR touching no visual
path, merges as before and says `visual #<n>: no visual check declared` or `no visual path
touched`. Main is not re-read after the check, so a merge onto a main that moved since was
judged against the older one. `implement/SKILL.md` § The merge, Visual PRs, is the interactive
lanes' version, which a controller judges by eye.
After each merge, before the next bundle starts, a repo that declares a
`- **Deploy**: `<command>`` line in that section (#1726; `{before}` is
current main's sha just before the merge) has the primary checkout
fast-forwarded and the command run there, read from main after the merge.
`deploy <tickets>: `<command>` -> exit <n>` and the last 15 output lines
(`deploy output: ...`) go to the progress file. A non-zero exit, a timeout, a
checkout that cannot fast-forward or a declaration that cannot be read ends the
drain with `stopped: deploy ...` naming the merged PR; merges already made stay
merged. An output line starting with the repo's `- **Owed marker**: `<text>``
(backticked, any number) or the default `owed:` is carried into the summary
as `    deploy: <line>` under its merged ticket. A repo with no `Deploy` line runs
nothing and prints nothing more.
A drain that stops mid-spec (a failed GitHub call, herdr down, a kill) leaves the spec
`in-progress` with its `drain anchor:` note and its `spec-<n>` workspace and run file
kept, and no pane; the next drain takes it up first (#2131). A resumed spec with no
live pane and no PR is not a gone worker: drain starts a fresh spec-run controller in
the kept workspace with `implement-dispatch --spec <n> --resume`, whose brief tells the
run to reopen its run file (`runfile.py resume`), and waits for it as for any run. That
restart is the one try the resume gets: if it fails to start it stops the drain (the
bundle stays resumable, and counts toward no handoff), and a restarted run that then
ends with no PR is handed over as any failed build is.
A PR whose settle fails only on a failed check first has that check's Actions runs
re-run once (`gh run rerun <run> --failed`, #2403), since a runner fault (a failed apt
fetch) is a red check with no code failure: drain logs `re-ran failed checks on <pr>: run
<id>` and settles again, and only a check still red is a failed bundle. One re-run per
head sha; a failed check with no Actions run behind it is a failed bundle at once.
A bundle that fails, other than idle or blocked with no PR (the resume was its try),
is given one more try by prompting the same worker with
the reason (waiting for it to start working before it looks again); a second
failure closes the worker's pane, labels the anchor and every claimed ticket
`ready-for-human` with a one-line comment, keeps the worktree, and the loop
moves on. A ticket whose workspace is kept is never picked again until that
workspace is removed. Two bundles in a row handed to Chris stop the loop
instead: that is the environment failing (auth, quota, herdr), not the tickets.
The worker's brief names the controller `drain`, which no session bears;
`implement/SKILL.md` § Control says what a worker does then (no messages, no
job notices, "PR up" is its stop), and `drain` waits for that stop.

Progress is one flushed line per event on stdout, which `job-run` copies into
the run's progress file as it happens: `bundle started: #<n> <title>; ...
pane <repo-short>-<anchor>` when a bundle's worker exists, `bundle ended: #<n>
... merged <pr> <sha>` or `... handed to Chris: <reason>` or `... deferred:
<line>` or `... stopped: <reason>` when it ends, then the summary. Before
the first bundle, one
`unresolved at start: #<n> <title>  <why>` per ready ticket whose
`Blocked by` cannot be read (one with none at all reads as unblocked),
worded as its `passed over:` line; the run goes on without it. A ticket the worker closed with no
PR is recorded as what closed it, from its `closed` event: `(landed on main,
no PR)` with that commit's sha, or with the sha of the main commit whose
message says `Closes #<n>` when a hand closed it after the trailer did not
fire; `moot (closed, no PR)` with no sha when neither exists; or an unverified
close with the reason, never as main's tip. This drain's last lines are one
`passed over: #<n> <why>` per ready ticket it did not build (human-held,
claimed, blocked, a kept workspace, not started), read fresh when a limit ends
the drain, and one
`ended: <cause>`: `queue empty`, `no startable ticket` (every queued ticket has
a kept workspace), `dispatch could not read GitHub` (every startable ticket was
passed over because `implement-dispatch` could not read GitHub for it, after
something else was built; a drain that built nothing for that reason is a
`stopped:` line and exit 1, never `nothing to drain`), `--once reached`,
`--max <n> reached`, or `stopped` beside its `stopped:` line. `ended:` is no `stopped:` line and leaves the exit code
alone. A queue read that comes back empty is read once more after 45 s, since
GitHub's label listing lags a relabel. `drain/SKILL.md`
reads these lines for its same-turn print, its status and its completion
report.

State lives in GitHub, git and herdr, nowhere else. An open, in-progress
ticket carrying drain's own `drain anchor:` comment is resumed (a worker
started by `implement-dispatch` outside drain has none, so it is never taken;
a dispatch that claimed nothing after the note, a refusal or an exit 75, ends
the ticket's drain notes in `drain anchor withdrawn:`, so a hand dispatch that
claims it later is not taken either, #2301)
and its worker or open PR is waited on and checked rather than rebuilt. A
bundle is the anchor plus the tickets its `drain bundle:` note names, never a
ticket only the PR closes, so a failed build never relabels another session's
claim. Only
repos whose origin owner is the `gh` login or on the owned-owners list
(`common/owners.py`, #2005).
"""

import argparse
import collections
import contextlib
import ctypes
import fcntl
import functools
import json
import os
import re
import resource
import shlex
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

for _dir in ("drain", "implement-spec", "implement", "common"):
    sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / _dir))

import extra_runs
import frontier
import owners
import pr_settle
import run_hold
import runfile
import scratch_run
import selector_check
import shellcmd
import tracker
import visual
from scratch_run import one_line
from selector_check import UNDECLARED

READY, HUMAN, CLAIMED = "ready-for-agent", "ready-for-human", frontier.CLAIMED_LABEL
NEEDS_INFO = "needs-info"
# What opens the reason `barren_specs` / `human_held_specs` give a spec read_queue passed over.
HELD_SPEC_REASONS = ("spec with no dispatchable slice", "slice #", "slices #")
ANCHOR_NOTE, BUNDLE_NOTE, HANDED_NOTE = (
    "drain anchor:",
    "drain bundle:",
    "drain could not land",
)
# Posted when a dispatch claimed nothing after `note_anchor`'s note: the note is then no claim
# of drain's, and `resumable` must not take a ticket a hand dispatch claims later (#2301).
WITHDRAWN_NOTE = "drain anchor withdrawn:"
CHOOSER_NOTE = "drain chooser:"  # never `BUNDLE_NOTE`: its digits would read as tickets
# The count a `drain bundle:` note ends with, which is not a ticket.
# `count_note` writes it and `CANDIDATES` strips it: change the two together.
CANDIDATES = re.compile(r"\(of \d+ candidates\)")
# The hidden line every issue comment of drain's ends with: `implement/SKILL.md` § The brief
# skips a comment ending in it, so a status note never reads as ticket text on the next run.
STATUS_MARKER = "<!-- agent-status -->"


def status(note):
    """`note` as drain posts it on an issue."""
    return f"{note}\n\n{STATUS_MARKER}"


# What the chooser's answer may be once `CANDIDATES` is cut: ticket numbers, with `#`,
# commas, semicolons, `and` and a closing period as separators, and nothing else
# (prose beside a number is no pick).
BARE_NUMBERS = re.compile(r"\s*#?\d+(?:[\s,;]+(?:and\s+)?#?\d+)*[\s,.;]*")


def count_note(k):
    return f"(of {k} candidates)"


BUNDLE_MAX = 8
MAX_CONSECUTIVE_FAILURES = 2


def consecutive_failure_stop(ctx, failures):
    """The stop reason once `failures` bundles in a row went to Chris, else `None`."""
    if failures < MAX_CONSECUTIVE_FAILURES:
        return None
    return (
        f"{failures} bundles in a row went to Chris; the environment is the likelier "
        f"cause (auth, quota, herdr, implement-dispatch). Check `herdr agent list` and the "
        f"logs in {ctx.log_dir}."
    )


# The caps, stated here and nowhere else: the equivalent of `ulimit -v 32G`
# (address space, not resident memory, hence generous) on the one-shot bundle
# chooser, and a three-hour wall clock for a worker to finish and for the seam.
# TERM and ctrl-C kill a subprocess's whole group; SIGKILL of drain kills only
# the chooser itself (PR_SET_PDEATHSIG). A worker is an interactive herdr
# session of its own: drain waits for it and never kills it.
MEMORY_CAP_BYTES = 32 << 30
WALL_CLOCK_SECONDS = 3 * 60 * 60
# A spec run builds every slice and reviews the whole, so its clock is longer.
SPEC_WALL_CLOCK_SECONDS = float(
    os.environ.get("DRAIN_SPEC_WALL_CLOCK_SECONDS", 12 * 60 * 60)
)
# Never a permission-skipping flag: the bundle chooser runs in the mode the
# harness already trusts for unattended work. (A worker's own mode is
# `implement-dispatch`'s.)
PERMISSION_MODE = "auto"
# How the wait on a worker is paced. Test hooks, not options: seconds between
# looks at the worker, and how long its pane may sit idle with no PR before the
# build counts as failed (an idle worker with a PR is done; one with none is
# usually waiting on a reviewer, which is why it is not failed at the first idle
# look; the ticket's evidence is a 22-minute wait, so the grace is longer).
POLL_SECONDS = float(os.environ.get("DRAIN_POLL_SECONDS", 15))
IDLE_GRACE_SECONDS = float(os.environ.get("DRAIN_IDLE_GRACE_SECONDS", 30 * 60))
CHOOSER_SECONDS = float(os.environ.get("DRAIN_CHOOSER_SECONDS", 15 * 60))
# Characters of each candidate's body and comments the chooser's prompt carries;
# the chooser may still open a ticket in full.
EXCERPT_CHARS = 400
# Characters of each closed ticket the visual judge's prompt carries.
TICKET_CHARS = 1500
# The longest one-line reason a failed bundle keeps; a visual hold's is longer, since it
# names two image directories and the judge's lines.
REASON_CHARS, VISUAL_REASON_CHARS = 300, 1500
# How long an empty queue read waits before it is read once more: GitHub's label
# listing lags a relabel by about 30 s, so a ticket readied just before the drain
# starts is not listed yet.
FRONTIER_RETRY_SECONDS = float(os.environ.get("DRAIN_FRONTIER_RETRY_SECONDS", 45))
# How long one `herdr agent get` may take: a herdr that hangs would otherwise stall
# an unattended drain with no message. Test hook, not an option.
HERDR_SECONDS = float(os.environ.get("DRAIN_HERDR_SECONDS", 30))
# Where `job-run` keeps one directory per run; a test points it elsewhere.
JOBS_DIR = os.environ.get(
    "DRAIN_JOBS_DIR", str(Path("~/.cache/agent-jobs").expanduser())
)
# How old a worker's background shell may be and still count as live work (#2350): the
# 10-minute per-test-file limit of the repo whose run hung. An older one is as good as hung,
# so the idle grace runs.
BACKGROUND_SHELL_SECONDS = 10 * 60
# What the harness's command line for a Bash tool shell carries: it sources its snapshot.
SHELL_MARKER = b"/shell-snapshots/snapshot-"
IDLE = ("idle", "done")
# `blocked` is a permission or question dialog nobody here can answer.
STALLED = ("blocked",)
# Consecutive failed looks at a worker (a `gh` or `herdr` call) before the wait
# gives up, so one transient error is not a failed build or a stopped drain.
LOOK_ERRORS = 5
# The controller named in every brief. No session bears it: the worker's "PR up"
# send to it finds nobody and the worker stops idle, which is what drain waits
# for. A question the worker would put to a controller goes unanswered the same
# way and shows as an idle worker with no PR.
CONTROLLER = "drain"

# `tracker` is the repo's issue tracker (`tracker.GhTracker`; a test gives `MemoryTracker`).
Ctx = collections.namedtuple("Ctx", "root repo default log_dir bundle_max want tracker")
# What an anchor is: a ticket built by a worker, or a spec parent built by a spec run.
TICKET, SPEC = "ticket", "spec"


class DrainError(Exception):
    """A step failed; the message is the reason handed to Chris."""


class MalformedParentError(DrainError):
    """A ticket's own parent declaration is malformed (`is_malformed_parent`): it is no
    slice of any spec. Any other `DrainError` from a parent read is a call that did not answer."""


def is_malformed_parent(exc):
    """Whether the `TrackerError` `exc`, from reading a ticket's parent, says the declaration
    is bad: one the parser cannot resolve, or one naming an issue that does not exist (gh's
    own `(HTTP 404)` marker, as `GhTracker.parent_link` reads it). Anything else is a call that
    did not answer."""
    return isinstance(exc, frontier.MalformedParent) or "(HTTP 404)" in str(exc)


class Deferred(Exception):
    """The seam exited `DEFER_EXIT`: the PR waits, open and queued, for a later pass (#2035).
    `line` is the seam's last output line; `view` is the PR, set by `check_merge`."""

    def __init__(self, line, view=None):
        super().__init__(line)
        self.line, self.view = line, view


class Hold(DrainError):
    """A failure the worker cannot fix: the PR goes to Chris at once, with no retry."""


class DoorHold(Hold):
    """The PR body does not call the change two-way (#2424): the merge is Chris's,
    as a `ready-for-human` ticket's is."""


class DoorReason(str):
    """The hand-off reason of a `DoorHold`. The build did not fail, so
    `record_bundle` ends the run of failures on it, as a merge does."""


class VisualHold(Hold):
    """The visual check (#2087) would not let the PR merge: handed to Chris with its reason,
    never sent back to the worker, which cannot judge a screenshot either."""


class Waiting(Exception):
    """A spec run idle with no PR whose open slices are all blocked: `blockers` are the tickets
    they wait on (#2317)."""

    def __init__(self, blockers):
        super().__init__(f"waiting on {refs(blockers)}")
        self.blockers = blockers


class DrainStop(Exception):
    """The loop cannot go on, and no ticket is at fault."""


class ReadFailed(Exception):
    """`implement-dispatch` refused a bundle because a GitHub read failed (exit
    `READ_FAILED_EXIT`), which says nothing about the ticket: the bundle is passed
    over and tried again once another bundle has ended (#2133)."""


class WorkerGone(DrainError):
    """The worker's herdr agent is gone and its build has no PR."""


class IdleAfterResume(DrainError):
    """A worker that will get no second try: still idle or blocked with no PR a grace
    after drain's one resume prompt, that prompt failing, or blocked with no PR past
    the grace (a prompt would be typed into a dialog it cannot answer)."""


def refs(tickets):
    """`#1 #2`: tickets as they are written in a line of output."""
    return " ".join(f"#{n}" for n in tickets)


def git(args, cwd, ok=(0,)):
    """`git <args>` in `cwd`: its stripped stdout; an exit outside `ok` is a `DrainError`."""
    try:
        return shellcmd.git(args, cwd=cwd, ok=ok).stdout.strip()
    except shellcmd.CmdError as exc:
        raise DrainError(str(exc)) from None


def labels_of(issue):
    """The label names of a REST or `gh issue view` issue, the one parser (`tracker.labels`)."""
    try:
        return tracker.labels(issue)
    except tracker.TrackerError as exc:
        raise DrainError(str(exc)) from exc


def asked(call, *args):
    """`call(*args)`, a call on `ctx.tracker`; a tracker that cannot answer is a `DrainError`."""
    try:
        return call(*args)
    except tracker.TrackerError as exc:
        raise DrainError(str(exc)) from None


def issue_view(ctx, n, fields):
    """`gh issue view`'s object for ticket `n` with the comma-separated `fields`."""
    return asked(ctx.tracker.issue_view, n, fields)


def relabel(ctx, n, add, also_remove=()):
    """Move ticket `n` from in-progress to `add` and drop drain's assignment;
    `also_remove` names labels to drop beside in-progress."""
    asked(ctx.tracker.relabel, n, [add], [CLAIMED, *also_remove], "@me")


def run_group(cmd, cwd, timeout, preexec=None):
    """`scratch_run.run_group`'s `(exit code, output)`; its wall clock is a `DrainError`."""
    try:
        return scratch_run.run_group(cmd, cwd, timeout, preexec=preexec)
    except scratch_run.ScratchError as exc:
        raise DrainError(str(exc)) from None


def _cap_session():
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_CAP_BYTES, MEMORY_CAP_BYTES))
    ctypes.CDLL(None).prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG: die with drain


def origin_slug(root):
    """`owner/name` of `root`'s origin; a remote that is not github.com is a `DrainError`."""
    try:
        slug = shellcmd.origin_slug(root)
    except shellcmd.CmdError as exc:
        raise DrainError(str(exc)) from None
    if slug is None:
        raise DrainError(f"origin of {root} is not a github.com repo")
    return slug


def read_frontier(ctx, retry=True):
    """`read_queue`, read once more after `FRONTIER_RETRY_SECONDS` when the
    queue came back empty (GitHub's label listing lags a relabel). A queue
    that is still empty is the answer: one retry, never a loop."""
    got = read_queue(ctx)
    if retry and not got[0]:
        time.sleep(FRONTIER_RETRY_SECONDS)
        got = read_queue(ctx)
    return got


def read_queue(ctx):
    """`(queue, waiting, stranded, passed, behind)`. `queue` is
    `[(number, title, kind)]`: the unblocked
    ready tickets and the clear spec parents, oldest first; the anchor is the
    first. A slice is neither: it is built inside its spec's run. `waiting` is
    the numbers of specs that have a ready slice and are not in the queue
    (not ready-for-agent, claimed, blocked), which drain cannot start.
    `stranded` is `[(number, why)]`: slices whose spec is closed or in another
    repo, which no spec run can build (#1485). `passed` is `[(number, why)]`:
    the other open ready tickets, which a drain passes over (human-held,
    claimed, blocked, unresolved, or carrying a non-dispatchable label). `behind` is
    `{spec: [upstream spec]}` for each queued spec that waits on another (#2166). The one read
    also releases each handed-over ticket's kept workspace (`release_handed`, #2317): it needs
    this READY listing, and a second read would shift the label-lag count the retry relies on."""
    listing = asked(ctx.tracker.issues, READY)
    release_handed(ctx, listing)  # before the frontier reads which workspaces are kept
    issues = {i["number"]: i for i in listing}
    try:
        buckets = frontier.frontier(
            ctx.repo, READY, tracker=Listed(ctx.tracker, listing)
        )
    except tracker.TrackerError as exc:
        raise DrainError(f"frontier: {exc}") from exc
    queue = [
        (t["number"], t["title"], kind)
        for kind, bucket in ((TICKET, "unblocked"), (SPEC, "spec"))
        for t in buckets[bucket]
    ]
    queue = sorted(
        (t for t in queue if HUMAN not in labels_of(issues[t[0]])), key=lambda t: t[0]
    )
    specs = {n for n, _, k in queue if k == SPEC}
    barren = human_held_specs(ctx, specs)
    barren.update(barren_specs(ctx, issues, buckets, specs - set(barren)))
    queue = [t for t in queue if t[0] not in barren]
    queue, held, behind = order_by_upstream_specs(ctx, issues, buckets, queue)
    barren.update(held)
    waiting = (
        {t["spec"] for t in buckets["slice"]} - {t[0] for t in queue} - set(barren)
    )
    stranded = [(t["number"], t["why"]) for t in buckets["stranded"]]
    return (
        queue,
        sorted(waiting),
        stranded,
        sorted(passed_over(ctx, issues, buckets) + list(barren.items())),
        behind,
    )


def barren_specs(ctx, issues, buckets, specs):
    """`{spec: why}` for each of `specs` (clear spec parents) with no unblocked slice on the
    frontier, so a spec run would open with nothing to build and end idle with no PR (#1974).
    The decision rests on the `slice` bucket alone. The `why` names the spec's blocked slices
    and their blockers when their parents can be read; a read that fails only shortens it, and
    never keeps a barren spec in the queue."""
    ready = {t["spec"] for t in buckets["slice"]}
    barren = [n for n in sorted(specs) if n not in ready]
    if not barren:
        return {}
    blocked = {
        t["number"]: (name, t)
        for name in ("blocked", "unresolved")
        for t in buckets[name]
    }
    held, unread = {n: [] for n in barren}, []
    for n, (name, entry) in blocked.items():
        try:
            parent = frontier.fetch_parent(ctx.tracker, issues[n])
        except tracker.TrackerError:
            unread.append(n)
            continue
        if parent and parent["number"] in held:
            held[parent["number"]].append((n, name, entry))
    why = {}
    for spec in barren:
        named = "; ".join(
            f"#{n} "
            + held_reason(
                name, e, native_blockers(ctx, issues[n]) if name == "blocked" else ()
            )
            for n, name, e in held[spec]
        )
        if named:
            why[spec] = f"spec with no dispatchable slice: {named}"
        elif unread:
            why[spec] = (
                "spec with no dispatchable slice found (the parent of "
                + refs(unread)
                + " could not be read, so its blocked slices are not named)"
            )
        else:
            why[spec] = "spec with no dispatchable slice (it has no ready slice)"
    return why


def upstream_specs(ctx, issues, buckets, specs):
    """`({spec: {upstream spec: [blocked slice]}}, {spec: why})` for each of `specs` (clear spec
    parents). The first maps a spec with a blocked slice that waits on a slice of another spec
    merged into that spec's integration branch and not yet on main (#2166): such a blocker is
    open until its spec's PR lands, and only a run of that spec lands it. The second names each
    spec whose blockers could not be read, so it is held and never anchored unchecked. A blocked
    ticket whose own parent declaration is malformed is skipped, as `barren_specs` does: it is
    not a slice of any queued spec, and one malformed ticket must not hold them all. A parent
    read that did not answer stops the drain (`DrainError`), as `human_held_specs` does (#2301)."""
    out, failed, parents, landed = {}, {}, {}, {}
    if not specs:
        return out, failed

    def parent_spec(issue):
        parent = frontier.fetch_parent(ctx.tracker, issue)
        return (
            parent["number"]
            if parent and frontier.SPEC_LABEL in tracker.labels(parent)
            else None
        )

    for t in buckets["blocked"]:
        issue = issues[t["number"]]
        try:
            spec = parent_spec(issue)
        except tracker.TrackerError as exc:
            if is_malformed_parent(exc):
                continue
            raise DrainError(f"parent of #{t['number']}: {exc}") from exc
        if spec not in specs or spec in failed:
            continue
        try:
            for b in t["blockers"] or ctx.tracker.native_blockers(issue):
                if b not in parents:
                    parents[b] = parent_spec(ctx.tracker.issue(b))
                up = parents[b]
                if up is None or up == spec:
                    continue
                if up not in landed:
                    landed[up] = frontier.fetch_landed(ctx.tracker, branch_of(up, SPEC))
                if b in landed[up]:
                    slices = out.setdefault(spec, {}).setdefault(up, [])
                    if t["number"] not in slices:
                        slices.append(t["number"])
        except tracker.TrackerError as exc:
            failed[spec] = (
                f"spec whose slice #{t['number']} could not be checked against other specs' "
                f"branches: {exc}"
            )
    return out, failed


def order_by_upstream_specs(ctx, issues, buckets, queue):
    """`(queue, held, behind)`: `queue` with each spec behind the specs its blocked slices wait on
    (`upstream_specs`), `{spec: why}` for each spec dropped from it (its blockers could not
    be read, or an upstream spec cannot be anchored: not in the queue, held itself, in a cycle,
    or with a kept workspace, which `anchors` skips), and `{spec: [upstream spec]}` for each
    spec left in the queue behind another (#2301)."""
    specs = {n for n, _, k in queue if k == SPEC}
    up, failed = upstream_specs(ctx, issues, buckets, specs)
    open_specs = {n for n, _, k in anchors(ctx, queue) if k == SPEC}
    ok = {}

    def startable(n, trail=()):
        if n not in ok:
            ok[n] = (
                n not in trail
                and n not in failed
                and all(
                    u in open_specs and startable(u, (*trail, n)) for u in up.get(n, {})
                )
            )
        return ok[n]

    def why_not(u):
        if u not in specs:
            return "it is not in the queue (not ready, claimed, blocked or held)"
        if u not in open_specs:
            return "its workspace is kept"
        return "it is held itself or in a cycle"

    held = dict(failed)
    for n in sorted(specs - set(failed)):
        if not startable(n):
            held[n] = "; ".join(
                f"{'slice' if len(sl) == 1 else 'slices'} {refs(sl)} wait on spec #{u} "
                f"(branch {branch_of(u, SPEC)}), merged there and not on main, and "
                f"spec #{u} cannot be anchored: {why_not(u)}"
                for u, sl in sorted(up[n].items())
                if not (u in open_specs and startable(u))
            )
    first, seen = [], set()

    def emit(t):
        if t[0] in seen or t[0] in held:
            return
        seen.add(t[0])
        for u in sorted(up.get(t[0], {})):
            emit(next(x for x in queue if x[0] == u))
        first.append(t)

    for t in queue:
        emit(t)
    return first, held, {n: sorted(u) for n, u in up.items() if n not in held and u}


def human_held_specs(ctx, specs):
    """`{spec: why}` for each of `specs` (clear spec parents) with an open slice that waits on
    Chris. A `ready-for-human` slice's PR needs Chris's merge, and `drain` has no controller
    session to hand that to, so the spec run would idle past its one resume and be handed to
    Chris as a failed build (#2006). A `needs-info` slice is not on the run's frontier at all,
    so the run would end without it and its integration PR would close it unbuilt (#2333).
    Read from each label's listing, not the frontier: such a slice usually lacks
    `ready-for-agent`, and a blocked one waits in a frontier bucket the run unblocks mid-run.
    A read that fails stops the drain, since a spec not known to be clear of such a slice must
    not anchor. A `needs-info` issue whose own parent line is malformed is skipped, as
    `upstream_specs` skips one: with no sub-issue link it is no queued spec's slice, and one
    rough draft must not stop every drain."""
    if not specs:
        return {}
    whys = collections.defaultdict(list)
    # (label, whether a malformed parent line is skipped rather than a stop)
    for label, skips_malformed in ((HUMAN, False), (NEEDS_INFO, True)):
        held = collections.defaultdict(list)
        try:
            for issue in ctx.tracker.issues(label):
                if issue.get("pull_request"):
                    continue
                try:
                    parent = frontier.fetch_parent(ctx.tracker, issue)
                except tracker.TrackerError as exc:
                    if skips_malformed and is_malformed_parent(exc):
                        continue
                    raise
                if parent and parent["number"] in specs:
                    held[parent["number"]].append(issue["number"])
        except tracker.TrackerError as exc:
            raise DrainError(f"{label} slices: {exc}") from exc
        for spec, ns in held.items():
            whys[spec].append(
                f"slice #{ns[0]} is {label}"
                if len(ns) == 1
                else f"slices {', '.join(f'#{n}' for n in sorted(ns))} are {label}"
            )
    return {spec: "; ".join(why) for spec, why in whys.items()}


def native_blockers(ctx, issue):
    """The open native blockers of `issue` that sit in this repo, `()` when the tracker cannot
    list them (a blocker in another repo raises): the reason then stays unnamed, not wrong."""
    try:
        return ctx.tracker.native_blockers(issue)
    except tracker.TrackerError:
        return ()


class Listed:
    """`inner` with `issues(label)` answering the one listing drain already read, so the frontier
    classifies the very issues `passed_over` names rather than a second read that could differ.
    Every other call goes to `inner`, which is never changed."""

    def __init__(self, inner, listing):
        self._inner, self._listing = inner, listing

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def issues(self, label):
        return list(self._listing)


UNRESOLVED = "blocker state unresolved:"  # opens `held_reason`'s wording for an `unresolved` entry


def held_reason(bucket, entry, native=()):
    """Why a `blocked` or `unresolved` frontier entry is held, the one wording `passed_over`
    and `barren_specs` share. `native` is the open native blockers read for an entry whose
    own list is empty (a native dependency)."""
    if bucket == "unresolved":
        return f"{UNRESOLVED} {entry['why']}"
    named = entry["blockers"] or list(native)
    if named:
        return "blocked by " + ", ".join(f"#{n}" for n in named)
    return f"blocked: {entry['why']}"


def passed_over(ctx, issues, buckets):
    """`[(number, why)]` for each open ready ticket that is not in the queue and
    not a slice (its spec run builds it, or `waiting:` / `stranded:` name it)."""
    why = {}
    for name in ("blocked", "unresolved"):
        for t in buckets[name]:
            # only an entry with no listed blocker is held by a native dependency
            unlisted = name == "blocked" and not t["blockers"]
            native = native_blockers(ctx, issues[t["number"]]) if unlisted else ()
            why[t["number"]] = held_reason(name, t, native)
    placed = {t["number"] for bucket in buckets.values() for t in bucket}
    for n, issue in issues.items():
        labels = labels_of(issue)
        if issue.get("pull_request") or (
            n in placed and n not in why and HUMAN not in labels
        ):
            continue
        if HUMAN in labels:
            why[n] = HUMAN
        elif n not in why:
            held = labels & frontier.NON_DISPATCHABLE_LABELS
            if CLAIMED in labels:
                why[n] = f"claimed ({CLAIMED})"
            elif issue.get("assignees"):
                why[n] = "claimed (assigned)"
            elif held:
                why[n] = f"label {', '.join(sorted(held))}"
            else:
                why[n] = "left off the frontier, reason not read"
    return sorted(why.items())


def pick(ctx):
    return read_frontier(ctx)[0]


def branch_of(n, kind):
    """The branch and workspace name `implement-dispatch` gives an anchor."""
    return f"{'spec' if kind == SPEC else 'implement'}-{n}"


def workspace_of(ctx, branch):
    return str(Path(ctx.root, ".claude", "worktrees", branch))


def workspace_path(ctx, n, kind):
    return workspace_of(ctx, branch_of(n, kind))


def anchors(ctx, queue):
    """The queue's tickets that may anchor a bundle: those with no kept
    workspace. A ticket drain handed to Chris keeps its workspace, and
    `implement-dispatch` refuses to start where one exists, so a re-readied one
    would stop every later drain at it."""
    return [t for t in queue if not Path(workspace_path(ctx, t[0], t[2])).is_dir()]


def handed_over(ctx, n):
    """Whether drain's latest note on ticket `n` is its hand-over note (`resumable` reads the
    same notes): the ticket was relabelled after it."""
    marks = [
        c["body"]
        for c in issue_view(ctx, n, "comments")["comments"]
        if c["body"].startswith((ANCHOR_NOTE, WITHDRAWN_NOTE, HANDED_NOTE))
    ]
    return bool(marks) and marks[-1].startswith(HANDED_NOTE)


def free_attempt(ctx, n):
    """`attempt-<n>-<k>` for the lowest `k` with no such branch and no such workspace."""
    k = 1
    while True:
        name = f"attempt-{n}-{k}"
        taken = git(
            ["rev-parse", "--verify", "--quiet", f"refs/heads/{name}"],
            cwd=ctx.root,
            ok=(0, 1),
        )
        if not taken and not Path(workspace_of(ctx, name)).exists():
            return name
        k += 1


_KEPT_SAID = (
    set()
)  # tickets whose open-PR `kept:` line is out, so a re-read says nothing twice


def release_handed(ctx, listing):
    """Move aside the kept workspace and branch of each ready ticket drain handed to Chris and
    Chris relabelled `ready-for-agent`, so the next build starts fresh (#2317):
    `implement-dispatch` refuses to start where either exists, and a removed workspace leaves
    its branch behind. The branch is renamed `attempt-<n>-<k>` and the workspace, when there is
    one, moved with it; a progress line says so. A ticket whose branch has an open PR is not
    moved: its build exists, and a `kept:` line names the PR. A move that fails is rolled back
    and said, and the ticket stays kept (`workspace kept` in the passed-over list). `listing`
    is `read_queue`'s one READY read, so the move adds none."""
    for issue in listing:
        n, labels = issue["number"], labels_of(issue)
        if issue.get("pull_request") or HUMAN in labels or CLAIMED in labels:
            continue
        branch = branch_of(n, SPEC if frontier.SPEC_LABEL in labels else TICKET)
        kept = workspace_of(ctx, branch)
        has_workspace = Path(kept).is_dir()
        try:
            has_branch = bool(
                git(
                    ["rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"],
                    cwd=ctx.root,
                    ok=(0, 1),
                )
            )
        except (
            DrainError
        ):  # no readable repo: nothing to move, and the dispatch says why
            has_branch = False
        if not (has_workspace or has_branch) or not handed_over(ctx, n):
            continue
        pr = open_pr(ctx, branch)
        if pr:
            if n not in _KEPT_SAID:
                _KEPT_SAID.add(n)
                say(
                    f"kept: #{n} {branch} has an open PR ({pr.get('url', 'no url')}) "
                    "and stays: merge or close it first"
                )
            continue
        attempt = free_attempt(ctx, n)
        try:
            if has_branch:
                git(["branch", "-m", branch, attempt], cwd=ctx.root)
            if has_workspace:
                try:
                    git(
                        ["worktree", "move", kept, workspace_of(ctx, attempt)],
                        cwd=ctx.root,
                    )
                except DrainError:
                    if has_branch:  # the branch goes back, so nothing is half moved
                        git(["branch", "-m", attempt, branch], cwd=ctx.root)
                    raise
        except DrainError as exc:
            say(f"not moved aside: #{n} {branch} ({one_line(exc, 200)})")
            continue
        say(
            f"moved aside: #{n} {'workspace and ' if has_workspace else ''}branch "
            f"{branch} -> {attempt} (handed to Chris, then readied again: a fresh build)"
        )


def refuse_behind(want, behind):
    """Refuse `--anchor` on a spec `order_by_upstream_specs` placed behind another: it anchors
    only after that spec (#2166), and `put_first` would move it ahead (#2301)."""
    if want in behind:
        up = ", ".join(f"#{u}" for u in behind[want])
        raise DrainError(
            f"--anchor #{want} waits on spec {up} (its blocked slices wait on slices merged "
            f"there and not on main): anchor {up} first"
        )


def put_first(queue, want):
    """`queue` with ticket `want` first; refused when it is not in it. The
    queue is the unblocked ready tickets, so `want` is open, ready and unblocked
    exactly when it is there."""
    chosen = [t for t in queue if t[0] == want]
    if not chosen:
        raise DrainError(
            f"--anchor #{want} is not an open, ready, unblocked ticket without a kept workspace"
        )
    return chosen + [t for t in queue if t[0] != want]


@contextlib.contextmanager
def claim_lock(ctx):
    """The lock `implement-dispatch` holds around its own claims, so a spec
    run dispatching at the same moment cannot claim the same ticket."""
    path = Path(
        "~/.implement-dispatch-claim-" + ctx.repo.replace("/", "__") + ".lock"
    ).expanduser()
    with path.open("a") as lock:
        for _ in range(
            90
        ):  # past `implement-dispatch`'s own retried reads under its lock (#2133)
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                time.sleep(1)
        else:
            raise DrainStop(f"could not get {path} in 90s")
        yield


_ANCHOR_NOTE = re.compile(re.escape(ANCHOR_NOTE) + r" (implement|spec)-(\d+)")


def anchor_kind(note, n):
    """`SPEC` or `TICKET` for the issue `n`'s own anchor note, `None` for a note
    that is not exactly what `note_anchor` writes: an unreadable note is never
    resumed as a ticket by default."""
    m = _ANCHOR_NOTE.fullmatch(note.strip().removesuffix(STATUS_MARKER).strip())
    return (
        {"implement": TICKET, "spec": SPEC}[m.group(1)]
        if m and int(m.group(2)) == n
        else None
    )


def note_anchor(ctx, anchor, kind):
    """True when the anchor is still ready and drain left its `drain anchor:`
    note, False when another claim took it since the pick (read again under the
    lock, as `implement-dispatch` does). The claim itself is `implement-dispatch`'s
    and comes after: the note first, so a kill between the two leaves a ready
    ticket with a stray note, which the next pick simply notes again, where the
    other order leaves an in-progress ticket no rerun resumes."""
    with claim_lock(ctx):
        view = issue_view(ctx, anchor, "state,labels")
        if (
            view["state"].lower() != "open"
            or READY not in labels_of(view)
            or CLAIMED in labels_of(view)
        ):
            return False
        note = status(f"{ANCHOR_NOTE} {branch_of(anchor, kind)}")
        asked(ctx.tracker.comment, anchor, note)
    return True


def withdraw_anchor(ctx, anchor):
    """Say the anchor's note is no claim of drain's, when its dispatch claimed nothing: the
    note is then the last drain mark on a ready ticket, and a hand dispatch that claims it
    later would read as drain's to resume (#2301). A ticket the dispatch did claim keeps its
    note. The claim is read under the lock `implement-dispatch` claims under. A note that
    cannot be posted is said, never a reason to fail the bundle: the dispatch's own outcome is
    the one reported. A drain killed before it gets here leaves the note `note_anchor`
    documents."""
    try:
        with claim_lock(ctx):
            if CLAIMED not in labels_of(issue_view(ctx, anchor, "labels")):
                note = status(f"{WITHDRAWN_NOTE} no claim followed")
                asked(ctx.tracker.comment, anchor, note)
    except DrainError as exc:
        say(
            f"warning: #{anchor}'s drain anchor note was not withdrawn ({one_line(exc, 150)}); "
            "a hand dispatch of it would be taken over by the next drain"
        )


def claimed_issues(ctx):
    """The open in-progress tickets, lowest first, with pull requests and human-held tickets
    dropped: the one claimed-queue read `resumable` and `claimed_slices` share."""
    claimed = asked(ctx.tracker.claimed)
    return sorted(
        (i for i in claimed if not i.get("pull_request") and HUMAN not in labels_of(i)),
        key=lambda i: i["number"],
    )


def resumable(ctx, ended):
    """`(number, kind)` of the lowest open in-progress ticket or spec whose
    latest drain comment is its anchor note, or `None`. A worker
    `implement-dispatch` started has none, a ticket drain handed to Chris
    ends in `HANDED_NOTE`, and an anchor whose dispatch claimed nothing ends in
    `WITHDRAWN_NOTE`, so none of them is taken.
    The open list can still carry a ticket just closed, so each candidate's
    state and labels are read again, and an anchor in `ended` (taken up by
    this drain and not since released as deferred) is never taken twice."""
    for issue in claimed_issues(ctx):
        if issue["number"] in ended:
            continue
        view = issue_view(ctx, issue["number"], "state,labels,comments")
        if view["state"].lower() != "open" or CLAIMED not in labels_of(view):
            continue
        marks = [
            c["body"]
            for c in view["comments"]
            if c["body"].startswith((ANCHOR_NOTE, WITHDRAWN_NOTE, HANDED_NOTE))
        ]
        kind = (
            anchor_kind(marks[-1], issue["number"])
            if marks and marks[-1].startswith(ANCHOR_NOTE)
            else None
        )
        if kind:
            return issue["number"], kind
    return None


def noted(ctx, anchor):
    """The numbers in `drain bundle:` comments posted after the anchor's latest
    claim: what the agent says it took. Digits are read with `findall`, so a
    note that wraps lines or ends in punctuation still parses; the
    `(of <k> candidates)` count is cut first, since it is not a ticket."""
    comments = issue_view(ctx, anchor, "comments")["comments"]
    start = max(
        (i for i, c in enumerate(comments) if c["body"].startswith(ANCHOR_NOTE)),
        default=-1,
    )
    return {
        int(x)
        for c in comments[start + 1 :]
        if c["body"].strip().startswith(BUNDLE_NOTE)
        for x in re.findall(r"\d+", CANDIDATES.sub("", c["body"]))
    } - {anchor}


_PARENTS = {}  # (repo, number) -> parent number or None; a ticket's parent does not change mid-drain


def parent_number(ctx, issue):
    """The number of the parent `issue` (a dict with `number` and `body`) names
    by the sub-issue link or a `Part of` line, or `None`. Read once per ticket:
    the idle wait asks every poll."""
    key = (ctx.repo, issue["number"])
    if key not in _PARENTS:
        try:
            parent = frontier.fetch_parent(ctx.tracker, issue)
        except tracker.TrackerError as exc:
            cls = MalformedParentError if is_malformed_parent(exc) else DrainError
            raise cls(f"parent of #{issue['number']}: {exc}") from exc
        _PARENTS[key] = parent and parent["number"]
    return _PARENTS[key]


def is_slice_of(ctx, n, spec):
    """Whether ticket `n` (read live) has `spec` as its parent."""
    body = issue_view(ctx, n, "body")["body"]
    return parent_number(ctx, {"number": n, "body": body}) == spec


def claimed_slices(ctx, spec):
    """The in-progress tickets whose parent is `spec`: the slices its run holds.
    Read live, since the spec run claims them, not drain. A ticket whose parent declaration is
    malformed is no spec's slice and is skipped; a parent read that did not answer raises
    `DrainError`, so a caller that stops panes or relabels never drops a slice it could not
    place (#2302)."""
    held = []
    for i in claimed_issues(ctx):
        if i["number"] == spec:
            continue
        try:
            if parent_number(ctx, i) == spec:
                held.append(i["number"])
        except (
            MalformedParentError
        ):  # a malformed parent is not this spec's, and not a reason to fail it
            continue
    return sorted(held)


def bundle_of(ctx, anchor, kind):
    """The anchor plus the tickets it is still holding: those the agent named, each read
    live, so a closed, human-held or unclaimed one is not the bundle's. A ticket the PR closes
    and no `drain bundle:` note names is never drain's to relabel (#2301). A spec's are the
    slices its run holds."""
    if kind == SPEC:
        return [anchor, *claimed_slices(ctx, anchor)]
    held = []
    for n in sorted(noted(ctx, anchor)):
        view = issue_view(ctx, n, "state,labels")
        if (
            view["state"].lower() == "open"
            and CLAIMED in labels_of(view)
            and HUMAN not in labels_of(view)
        ):
            held.append(n)
    return [anchor, *held]


def agent_name(ctx, lead, kind):
    """The herdr agent `implement-dispatch` names its worker: the checkout's
    directory name cut to fit 32 characters with `-<lead>` (`-spec-<lead>` for a
    spec run), as that command does (`implement_dispatch.rs`)."""
    suffix = f"-spec-{lead}" if kind == SPEC else f"-{lead}"
    return Path(ctx.root).name[: 32 - len(suffix)] + suffix


def agent_info(name):
    """The worker's herdr record (`agent_status`, `pane_id`, ...), or `None` when
    herdr has no such agent. Any other herdr failure is a `DrainStop`: a herdr
    that cannot be asked is not a worker that is gone."""
    try:
        return shellcmd.herdr_agent(name, timeout=HERDR_SECONDS)
    except shellcmd.CmdError as exc:
        raise DrainStop(str(exc)) from None


def agent_status(name):
    info = agent_info(name)
    return info and info["agent_status"]


def stop_worker(name):
    """Close the worker's pane, so a bundle handed to Chris does not keep working
    beside the next one. The workspace stays for inspection; the session's
    transcript stays with claude. Best effort, and it says what happened: `True` when
    the pane is closed or the worker is already gone, `False` when herdr could not be
    asked or could not close it, so a worker that may still be working is never worded
    as a closed pane."""
    try:
        info = agent_info(name)
        if info:
            shellcmd.herdr(["pane", "close", info["pane_id"]], timeout=HERDR_SECONDS)
    except (DrainStop, DrainError, KeyError, OSError, shellcmd.CmdError):
        return False
    return True


def ticket_text(view, limit):
    """A ticket view's body and comments as one line cut to `limit`; a ticket
    with neither says so rather than rendering blank."""
    text = " ".join([view["body"] or "", *(c["body"] or "" for c in view["comments"])])
    return one_line(text, limit) or "(empty body, no comments)"


def excerpt(ctx, n):
    """A candidate's body and comments, read live and cut to `EXCERPT_CHARS`, so
    the chooser judges from text and the log shows what it judged from. A ticket
    that cannot be read says so: a blank excerpt would read as an empty ticket.
    A ticket unblocked by GitHub's native dependencies alone may have no body and
    no comments, and says so rather than rendering blank."""
    try:
        view = issue_view(ctx, n, "body,comments")
    except DrainError as exc:
        return f"(body not read: {one_line(exc, 80)})"
    return ticket_text(view, EXCERPT_CHARS)


def chooser_prompt(anchor, others, bundle_max):
    """`others` is `(number, title, excerpt)` per candidate."""
    listing = (
        "\n".join(f"- #{n} {title}: {text}" for n, title, text in others) or "- (none)"
    )
    return (
        f"Bundle choice for an unattended drain. #{anchor} is the anchor ticket to build next. Other unblocked "
        f"ready tickets, each with the start of its body and comments:\n{listing}\n"
        f"Open any that look related to #{anchor} in full (`gh issue view <n>`, body and comments) and pick those "
        f"you would naturally fix in the same PR, at most {bundle_max - 1} of them. Change nothing. "
        f"Your last line is exactly `{BUNDLE_NOTE} <numbers, the anchor first>`, with no other numbers; "
        f"`{BUNDLE_NOTE} {anchor}` when none belong."
    )


def ask_claude(ctx, prompt, log):
    """`(exit code, output)` of one headless `claude -p` turn, as the chooser and
    the visual judge run it: `log` already holds the prompt, and gets the output
    appended. A turn past `CHOOSER_SECONDS` is a `DrainError`."""
    code, text = run_group(
        ["claude", "-p", prompt, "--permission-mode", PERMISSION_MODE],
        ctx.root,
        CHOOSER_SECONDS,
        preexec=_cap_session,
    )
    with Path(log).open("a") as out:
        out.write(text)
    return code, text


def choose_bundle(ctx, anchor, others, log):
    """`([anchor, ...], why)`: the tickets one headless session picks from the
    other unblocked ready ones, read from its last `drain bundle:` line, and a
    reason when it did not answer. It is one turn with no reviewer to wait for,
    so `-p` is safe here. A chooser that fails, times out or answers with nothing
    usable gives the anchor alone and the reason: bundling is an optimization,
    never a reason not to build, and the reason is left on the ticket."""
    if not others:
        return [anchor], None
    prompt = chooser_prompt(
        anchor, [(n, t, excerpt(ctx, n)) for n, t in others], ctx.bundle_max
    )
    with (
        Path(log).open("w") as out
    ):  # the prompt first, so a chooser that fails still leaves what it was given
        out.write(prompt + "\n\n--- chooser output ---\n")
    try:
        code, text = ask_claude(ctx, prompt, log)
    except DrainError as exc:
        return [anchor], one_line(exc, 120)
    lines = [x for x in text.splitlines() if x.strip().startswith(BUNDLE_NOTE)]
    if code or not lines:
        return [
            anchor
        ], f"the chooser exited {code} and gave no `{BUNDLE_NOTE}` line (log {log})"
    allowed = {n for n, _ in others}
    answer = CANDIDATES.sub("", lines[-1]).strip()[len(BUNDLE_NOTE) :]
    if not BARE_NUMBERS.fullmatch(answer):
        return [anchor], (
            f"the chooser's `{BUNDLE_NOTE}` line is not bare ticket numbers: "
            f"{one_line(lines[-1], 120)} (log {log})"
        )
    numbers = [int(x) for x in re.findall(r"\d+", answer)]
    if numbers[0] != anchor:
        return [anchor], (
            f"the chooser's `{BUNDLE_NOTE}` line does not start with the anchor #{anchor}: "
            f"{one_line(lines[-1], 120)} (log {log})"
        )
    picked = []
    for n in numbers[1:]:
        if n in allowed and n not in picked:
            picked.append(n)
    if numbers[1:] and not picked:
        return [anchor], (
            f"none of the chooser's other numbers is a candidate: "
            f"{one_line(lines[-1], 120)} (log {log})"
        )
    return [anchor, *picked[: ctx.bundle_max - 1]], None


# `implement-dispatch`'s exit for a refusal whose cause is a failed GitHub read (EX_TEMPFAIL).
READ_FAILED_EXIT = 75
# Its exit for a refusal only waiting clears: the session cap or the repo's
# worker cap (EX_UNAVAILABLE).
AT_CAP_EXIT = 69


def dispatch(ctx, bundle, kind, resume=False):
    """Start the bundle's worker through `implement-dispatch`, the one dispatch
    path: claim, worktree, herdr pane, brief. A refusal claims and creates
    nothing, so it is the environment's (herdr down, onboarding) and stops the
    drain rather than looping over one ticket. A failure after the claim (herdr
    failing once the workspace exists) leaves the claim and the workspace in
    place: that is this bundle's failed build, not the environment's. A refusal
    whose cause is a failed GitHub read (exit `READ_FAILED_EXIT`) is `ReadFailed`:
    the ticket was never judged, so it is passed over, not a stop. With `resume`
    (a spec run's kept workspace, #2131) any other failure is a `DrainStop`: the spec was
    claimed by the run being resumed, so the failure is the environment's and
    the bundle stays resumable. A refusal at a cap (exit `AT_CAP_EXIT`) is
    neither: drain says `waiting:`, waits in `implement-dispatch --await-slot`
    and dispatches again; a wait that fails stops the drain."""
    # Several numbers are one clump only when the caller says so (#1701).
    if kind == SPEC:
        which = ["--spec", str(bundle[0])] + (["--resume"] if resume else [])
    else:  # a clump is several numbers and says so
        which = (["--clump"] if len(bundle) > 1 else []) + [str(n) for n in bundle]
    while True:
        out = subprocess.run(
            [
                "implement-dispatch",
                "--repo",
                ctx.root,
                "--controller",
                CONTROLLER,
                *which,
            ],
            capture_output=True,
            text=True,
        )
        if out.returncode != AT_CAP_EXIT:
            break
        say(f"waiting: #{bundle[0]} {one_line(out.stderr or out.stdout, 250)}")
        await_slot(ctx, bundle, kind)
    if out.returncode:
        reason = "implement-dispatch failed: " + one_line(out.stderr or out.stdout, 250)
        if out.returncode == READ_FAILED_EXIT:
            raise ReadFailed(one_line(out.stderr or out.stdout, 250))
        if resume:
            raise DrainStop(
                f"implement-dispatch --resume failed: {one_line(out.stderr or out.stdout, 250)}"
            )
        view = issue_view(ctx, bundle[0], "labels")
        if CLAIMED in labels_of(view):
            raise DrainError(reason)
        raise DrainStop(reason.replace("failed", "refused", 1))


def await_slot(ctx, bundle, kind):
    """Block until `implement-dispatch` has room for this bundle, or until its
    wait reaches its own bound (exit `AT_CAP_EXIT`): the caller dispatches
    again either way, and a box still full is said again."""
    spec = ["--spec", str(bundle[0])] if kind == SPEC else []
    out = subprocess.run(
        ["implement-dispatch", "--repo", ctx.root, "--await-slot", *spec],
        capture_output=True,
        text=True,
    )
    if out.returncode not in (0, AT_CAP_EXIT):
        raise DrainStop(
            f"implement-dispatch --await-slot failed: {one_line(out.stderr or out.stdout, 250)}"
        )


def spec_waiting_on(ctx, spec):
    """The open tickets that block `spec`'s remaining slices, `[]` when the spec is not waiting
    on any (#2317). Waiting needs every open slice of the spec to be a blocked one whose
    blockers can be named, so these are no wait: a ready slice, an unresolved one, a blocked one
    with no nameable blocker, a `ready-for-human` or `needs-info` slice (it needs Chris, not a
    blocker), or a read that fails. A spec is never held back on a guess. The frontier is the
    reader, as at pick time (`barren_specs`)."""
    try:
        listing = asked(ctx.tracker.issues, READY)
        issues = {i["number"]: i for i in listing}
        buckets = frontier.frontier(
            ctx.repo, READY, tracker=Listed(ctx.tracker, listing)
        )
        if any(t["spec"] == spec for t in buckets["slice"]) or human_held_specs(
            ctx, {spec}
        ):
            return []
        blockers = set()
        for name in ("blocked", "unresolved"):
            for t in buckets[name]:
                try:
                    if parent_number(ctx, issues[t["number"]]) != spec:
                        continue
                except MalformedParentError:
                    continue
                named = (
                    t["blockers"] or native_blockers(ctx, issues[t["number"]])
                    if name == "blocked"
                    else ()
                )
                if not named:
                    return []
                blockers.update(named)
        return sorted(blockers)
    except (DrainError, tracker.TrackerError):
        return []


def slices_working(ctx, spec):
    """Whether any slice worker of `spec` is `working`, or idle beside live work in its
    workspace (`live_work`, #2227, #2350): the spec run's pane sits idle while it waits
    on them, which is no failed build. A subagent slice has no pane: it is working when
    there is live work in its worktree, which the run file names."""
    trees, settled, unread = subagent_trees(ctx)
    for n in claimed_slices(ctx, spec):
        if any(live_work(tree, subagent=True) for tree in trees.get(n, ())):
            return True
        status = agent_status(agent_name(ctx, n, TICKET))
        # A slice with neither a pane nor a subagent worktree may be the subagent of
        # a run file that could not be read: a failed look, never "not working".
        if status is None and n not in trees and n not in settled and unread:
            raise DrainError(f"a run file cannot be read: {unread}")
        if status is None or status in STALLED:
            continue
        if status not in IDLE:
            return True
        if live_work(workspace_path(ctx, n, TICKET)):
            return True
    return False


def subagent_trees(ctx):
    """`({ticket: [worktree]}, settled, unread)`: the worktrees of the unsettled subagent
    clumps in every run file whose target is this checkout, the tickets of the ones that
    landed or closed (a landed slice stays claimed until the integration PR, and has no
    pane), and why the first run file that could not be read could not, else `None`. A run
    file is a `.json` with its `.lock` beside it, which leaves out the candidates and
    in-flight files a controller keeps there."""
    cache = Path(runfile.cache_root(runfile.env_root()))
    here = os.path.realpath(ctx.root)
    trees, settled, unread = {}, set(), None
    try:
        names = sorted(p.name for p in cache.iterdir())
    except FileNotFoundError:  # no run has started
        return trees, settled, unread
    except OSError as exc:
        raise DrainError(f"the run files in {cache} cannot be listed: {exc}") from None
    for name in names:
        if not name.endswith(".json") or f"{name}.lock" not in names:
            continue
        run_id = name.removesuffix(".json")
        try:
            raw = json.loads((cache / name).read_text())
            # A run file from before `repo` names no checkout, so it is not this one's.
            if raw.get("repo") != here:
                continue
            clumps = runfile.load(run_id, str(cache))["clumps"]
        except (OSError, ValueError, AttributeError, runfile.RunFileError) as exc:
            unread = unread or f"{name}: {one_line(exc, 150)}"
            continue
        for entry in clumps:
            if entry["kind"] != runfile.SUBAGENT:
                continue
            if runfile.settled(entry):
                settled.update(entry["tickets"])
                continue
            for n in entry["tickets"]:
                trees.setdefault(n, []).append(entry["workspace"])
    return trees, settled, unread


def live_work(workspace, subagent=False):
    """Whether a `job-run` job or a young background shell is alive in `workspace`, a
    subagent's worktree when `subagent`."""
    return live_job(workspace) is not None or live_shell(workspace, own_cwd=subagent)


def inside(path, root):
    return path == root or path.startswith(root + os.sep)


def live_shell(workspace, own_cwd=False):
    """Whether a Bash tool shell, at most `BACKGROUND_SHELL_SECONDS` old, has a session
    running in `workspace` (or below it) (#2350). A worker that ended its turn to
    wait on a `run_in_background` call, or on a call the harness moved to the background at
    its timeout, sits idle with no `job-run` record. The shell is the one carrying
    `SHELL_MARKER` whose parent does not: a subshell it forked carries it too, and a young
    one must not keep a hung shell alive. The parent is the session, so its directory is
    asked, not the shell's, which may have `cd`ed elsewhere. A subagent's session is the
    controller's own process, which sits outside the subagent's worktree, so `own_cwd` asks
    the shell's directory as well."""
    root = os.path.realpath(workspace)
    try:
        uptime = float(Path("/proc/uptime").read_text().split()[0])
        pids = [p.name for p in Path("/proc").iterdir() if p.name.isdigit()]
    except OSError as exc:  # a failed look, never "no shell"
        raise DrainError(f"/proc cannot be read: {exc}") from None
    ticks = os.sysconf("SC_CLK_TCK")
    for pid in pids:
        try:
            if SHELL_MARKER not in Path(f"/proc/{pid}/cmdline").read_bytes():
                continue
            # The fields after the parenthesised name: ppid is the 2nd, start time the 20th.
            stat = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()
            parent = stat[1]
            if SHELL_MARKER in Path(f"/proc/{parent}/cmdline").read_bytes():
                continue
            cwds = [os.path.realpath(Path(f"/proc/{parent}/cwd").readlink())]
            if own_cwd:
                cwds.append(os.path.realpath(Path(f"/proc/{pid}/cwd").readlink()))
        except OSError:  # it ended while we looked, or is not ours to read
            continue
        if (
            any(inside(cwd, root) for cwd in cwds)
            and uptime - int(stat[19]) / ticks <= BACKGROUND_SHELL_SECONDS
        ):
            return True
    return False


def live_job(workspace):
    """The name of a `job-run` job still alive whose wrapper runs in `workspace` (or below
    it), else `None`. A worker that started one and ended its turn to wait for it sits idle
    with no PR, which is no failed build (#1715). `job-run` records no directory of its own,
    so the wrapper's pid is asked for its cwd. A run with an `exit` record, no readable pid, a
    dead pid, a pid that is no `job-run` process (a run killed with no `exit` record keeps its
    directory for days, and its pid may be reused) or a cwd we may not read is not live."""
    root = os.path.realpath(workspace)
    try:
        names = sorted(p.name for p in Path(JOBS_DIR).iterdir())
    except FileNotFoundError:  # no jobs directory is no job
        return None
    except OSError as exc:  # one that cannot be read is a failed look, never "no job"
        raise DrainError(
            f"the jobs directory {JOBS_DIR} cannot be read: {exc}"
        ) from None
    for name in names:
        run = Path(JOBS_DIR, name)
        if (run / "exit").exists():
            continue
        try:
            with (run / "pid").open() as f:
                pid = int(f.read().strip())
            with Path(f"/proc/{pid}/cmdline").open("rb") as f:
                if b"job-run" not in f.read():
                    continue
            cwd = os.path.realpath(Path(f"/proc/{pid}/cwd").readlink())
        except (OSError, ValueError):
            continue
        if inside(cwd, root):
            return name
    return None


def wait_for_worker(ctx, branch, agent, bundle, spec=None, resumed=None):
    """`"pr"` once the branch has an open PR and its worker has gone idle (or is
    gone), `"closed"` when it went idle with every ticket closed and no PR
    (the light tier lands on main itself, or a ticket was closed as moot). A
    worker blocked with no PR past the grace, a vanished one with
    neither, and the wall clock are failed builds. A look that errors (`gh`,
    herdr) is tried again; `LOOK_ERRORS` in a row end the wait. `spec` is the spec number when the worker is a spec run:
    its wall clock is `SPEC_WALL_CLOCK_SECONDS`, and a slice worker at work
    restarts its idle grace, as does live work in the workspace of an
    idle worker (`live_work`): the wall clock still ends the wait. A
    worker idle past the grace with no PR is prompted once (`resume`, a spec run's idle
    slice workers first, `resume_slices`) and its grace restarts; idle again past it, or blocked, is an `IdleAfterResume`
    (#1710, #2151). `resumed` is the set of agents already resumed, which a
    bundle's waits share so a worker is resumed once, not once per wait. A spec run's
    `bundle` grows in place with the slices it claims (#2302), which `work` reads after the
    wait; `"closed"` means the spec is closed and no slice is still claimed."""
    limit = SPEC_WALL_CLOCK_SECONDS if spec else WALL_CLOCK_SECONDS
    deadline, stalled_since, errors = time.monotonic() + limit, None, 0
    resumed = (
        set() if resumed is None else resumed
    )  # the agents resumed so far, shared by a bundle's waits
    while True:
        try:
            held = []
            if (
                spec
            ):  # the slices its run claims join the bundle (recorded when it closes)
                held = claimed_slices(ctx, spec)
                bundle += [n for n in held if n not in bundle]
            status = agent_status(agent)
            outcome, busy = None, False
            if status is None or status in IDLE:
                if open_pr(ctx, branch):
                    outcome = "pr"
                elif (
                    all(
                        issue_view(ctx, n, "state")["state"].lower() == "closed"
                        for n in (bundle[:1] if spec else bundle)
                    )
                    and not held
                ):
                    outcome = "closed"
                elif status is None:
                    raise WorkerGone(
                        f"the worker {agent} is gone and the build has no PR"
                    )
            if (
                not outcome
                and status is not None
                and (status in IDLE or status in STALLED)
            ):
                if spec:
                    busy = slices_working(ctx, spec)
                if status in IDLE and not busy:
                    busy = live_work(workspace_of(ctx, branch))
            errors = 0
        except WorkerGone:
            raise
        except (DrainError, DrainStop):
            errors += 1
            if errors >= LOOK_ERRORS:
                raise
        else:
            if outcome:
                return outcome
            if (status in IDLE or status in STALLED) and not busy:
                stalled_since = stalled_since or time.monotonic()
                if time.monotonic() - stalled_since >= IDLE_GRACE_SECONDS:
                    if spec and status in IDLE and not held:
                        blockers = spec_waiting_on(ctx, spec)
                        if blockers:
                            raise Waiting(blockers)
                    if status in IDLE and agent not in resumed:
                        resumed.add(
                            agent
                        )  # before the prompt: one that failed was still the one
                        stalled_since = None
                        resume_slices(ctx, spec, held)
                        try:
                            resume(ctx, agent, spec)
                        except WorkerGone:
                            raise
                        except DrainError as exc:  # the one resume was this prompt
                            raise IdleAfterResume(
                                f"the worker {agent} is {status} with no PR, and drain's one "
                                f"resume prompt failed: {one_line(exc, 150)}"
                            ) from None
                    elif agent in resumed:
                        raise IdleAfterResume(
                            f"the worker {agent} is {status} with no PR, and drain's one "
                            "resume prompt did not help"
                        )
                    else:  # blocked: a prompt would be typed into a dialog, so hand it over
                        raise IdleAfterResume(
                            f"the worker {agent} is {status} with no PR past the grace, "
                            "waiting on something drain cannot answer"
                        )
            else:
                stalled_since = None
        if time.monotonic() > deadline:
            raise DrainError(f"the worker {agent} passed the {limit}s wall clock")
        time.sleep(POLL_SECONDS)


def open_pr(ctx, branch):
    prs = asked(ctx.tracker.open_prs, branch)
    return prs[0] if prs else None


def run_in_scratch_tree(ctx, cmd, log, head, main):
    """`scratch_run.run_in_scratch_tree` on `main` (current main's sha) with
    `head` merged in, under the worker's wall clock. The command exiting
    `DEFER_EXIT` is a `Deferred` carrying the log's last line; any other
    failure there is a `DrainError`."""
    try:
        scratch_run.run_in_scratch_tree(
            ctx.root, main, cmd, log, WALL_CLOCK_SECONDS, head=head
        )
    except scratch_run.ScratchError as exc:
        if exc.code == DEFER_EXIT:
            raise Deferred(last_line(log)) from None
        raise DrainError(str(exc)) from None


def last_line(log):
    """The per-change command's last non-blank output line (what the log holds
    after its `RUNNING` line), cut to one short line; what stands for it when
    the command printed nothing, or when the log cannot be read."""
    try:
        with Path(log).open(errors="replace") as f:
            lines = f.read().splitlines()
    except OSError as exc:
        return f"the seam exited {DEFER_EXIT}; its log could not be read ({one_line(exc, 150)})"
    start = max((i for i, x in enumerate(lines) if x.startswith(RUNNING)), default=-1)
    said = [x for x in lines[start + 1 :] if x.strip()]
    return (
        one_line(said[-1], 200)
        if said
        else f"the seam exited {DEFER_EXIT} with no output"
    )


SELECTOR_CHECK = str(
    Path(__file__).absolute().parent / ".." / "implement" / "selector_check.py"
)
# What the run writes to its log before the per-change command, so a failure
# names the command that ran, not the shell around it.
RUNNING = "per-change command: "


# The most `TESTS_JOBS` the run gets: `tests/all.sh`'s `linked_cap`, the
# width an undeclared run in a linked worktree gets (#1808). The scratch
# tree's run is no declared job either (#1949). A test holds the two equal.
SEAM_JOBS = 4
# How many times main may move under the merge's check before drain gives up:
# each move means the checked tree is not the one the merge would land.
BASE_CHECKS = 3
# The seam exit that defers a PR instead of failing it (#2035): sysexits.h's
# `EX_TEMPFAIL`, "try again later". `drain/SKILL.md` § The seam's exit codes states it
# for the repos that declare a seam; every other non-zero exit is a failed build.
DEFER_EXIT = 75
# What opens drain's one note on a deferred PR, kept current rather than posted again.
DEFERRED_NOTE = "deferred:"
# The PR body line a worker under drain writes for the commit its green run
# covered (#1949).
SEAM_RUN_AT = re.compile(r"^Seam run at:(.*)$", re.MULTILINE)
SEAM_RUN_SHA = re.compile(r" ([0-9a-f]{40})\s*")


def seam_jobs():
    """`TESTS_JOBS` for the run: drain's own `TESTS_JOBS` when it is a smaller
    positive number, else `SEAM_JOBS`. The cap only ever lowers the width."""
    try:
        asked = int(os.environ.get("TESTS_JOBS", ""))
    except ValueError:
        return SEAM_JOBS
    return asked if 0 < asked < SEAM_JOBS else SEAM_JOBS


def worker_ran_on(body):
    """The full sha every `Seam run at:` line of the PR body names, else
    `None`: no line, any line that is not a bare full sha (even beside a valid one),
    or two lines naming different shas all keep the rerun."""
    found = [SEAM_RUN_SHA.fullmatch(x) for x in SEAM_RUN_AT.findall(body or "")]
    shas = {m.group(1) for m in found if m}
    return shas.pop() if len(shas) == 1 and all(found) else None


def skip_reason(ctx, head, body, main):
    """The `seam rerun skipped:` comment when the rerun would repeat the
    worker's green run, else `None`. These are #1616's three checks
    (`implement/SKILL.md` § The merge step 3): current main (`main`, read
    after the fetch) is in `head`, the body's `Seam run at:` sha is `head`,
    and the seam section is the same at both. A fourth keeps the module
    docstring's rule that a section declaring no command merges nothing:
    main's section must resolve a command. Any check that cannot answer
    keeps the rerun. The skip never passes over a step that would defer
    (`DEFER_EXIT`): the worker's run is the same command on the same tree,
    and a deferral there is no green run, so it writes no `Seam run at:`."""
    if worker_ran_on(body) != head:
        return None
    try:
        if shellcmd.git(
            ["merge-base", "--is-ancestor", main, head], cwd=ctx.root, ok=(0, 1)
        ).returncode:
            return None
    except shellcmd.CmdError:
        return None
    tool = [sys.executable, SELECTOR_CHECK]
    same = subprocess.run(
        [
            *tool,
            "seam-section",
            "--root",
            ctx.root,
            "--base-rev",
            main,
            "--head-rev",
            head,
        ],
        capture_output=True,
        text=True,
    )
    if same.returncode or same.stdout.strip() != "same":
        return None
    if subprocess.run(
        [*tool, "command", "--root", ctx.root, "--rev", main], capture_output=True
    ).returncode:
        return None
    return f"seam rerun skipped: {ctx.default} {main} is in the head {head}, worker's run at {head}"


def seam(ctx, head, log, pr, body):
    """The merge's run, as the module docstring states it, on the PR head
    merged into current main in a throwaway worktree; returns the main sha
    it checked against. The command's own exit status is what comes out,
    never the `selector:` comment's; a resolver refusal raises with its
    reason, before anything runs. Skipped, with its comment on the PR, when
    `skip_reason` finds the worker's run covered this tree; a comment that
    cannot be posted runs it anyway, so no merge lands with neither
    record. Then each extra run the diff triggers (`extra_runs_owed`) runs,
    but one the skip covers and the PR body vouches for, which the skip
    comment names (#2211)."""
    git(["fetch", "-q", "origin"], cwd=ctx.root)
    main = git(["rev-parse", ctx.default], cwd=ctx.root)
    # the commands run in the scratch tree, not in drain's cwd
    log = str(Path(log).absolute())
    stem = str(Path(log).with_suffix(""))
    owed, done = None, set()
    judge_log = stem + "-extra-judge.log"
    skipped = skip_reason(ctx, head, body, main)
    if skipped:
        owed = extra_runs_owed(ctx, main, head, body, judge_log)
        counts = {c: n for c in owed if (n := vouched(ctx, main, head, c, body))}
        note = "".join(
            f"; extra run skipped: {c} ({n} at {head})" for c, n in counts.items()
        )
        try:
            ctx.tracker.comment(pr, skipped + note)
            done = set(counts)
        except tracker.TrackerError:
            skipped = None
    if not skipped:
        per_change_run(ctx, head, main, log, pr)
    if owed is None:
        owed = extra_runs_owed(ctx, main, head, body, judge_log)
    for i, command in enumerate(owed, 1):
        if command not in done:
            extra_run(ctx, head, main, command, f"{stem}-extra-{i}.log", pr)
    return main


def per_change_run(ctx, head, main, log, pr):
    """The per-change command on `head` merged into `main`."""
    state = shlex.quote(str(Path(log).with_suffix("")) + "-selector.json")
    tool = (
        f"{shlex.quote(sys.executable)} {shlex.quote(os.path.normpath(SELECTOR_CHECK))}"
    )
    base = f"--root . --rev {shlex.quote(main)}"
    cmd = (
        f"export TESTS_JOBS={seam_jobs()}; cmd=$({tool} command {base}) || exit 1; "
        f"if {tool} list {base} --state {state}; then "
        f"{tool} comment {base} --state {state} --pr {pr} --repo {shlex.quote(ctx.repo)}; fi; "
        f"printf '{RUNNING}%s\\n' \"$cmd\"; "
        'sh -c "$cmd"'
    )
    run_on_merged(ctx, "seam", cmd, log, head, main)


def run_on_merged(ctx, what, cmd, log, head, main):
    """`cmd` on `head` merged into `main` (`run_in_scratch_tree`), its failure
    named as `what`'s."""
    with contextlib.suppress(FileNotFoundError):
        # a conflict writes no log, and an earlier drain's must not answer for it
        Path(log).unlink()
    try:
        run_in_scratch_tree(ctx, cmd, log, head, main)
    except DrainError as exc:
        raise DrainError(
            f"{what} {seam_failure(log) or exc} on the PR merged into main"
        ) from exc


def extra_runs_owed(ctx, main, head, body, log):
    """The extra-run commands the PR owes: those its diff triggers, as a
    headless judge reads `main`'s seam section (`extra_runs.py`), and those the
    PR `body` reports; `[]` with no judge asked when the section names none. A section that cannot be read and a judge that
    fails or answers unreadably are a `Hold`, never "none triggered"."""
    text, why = selector_check.agents_text(ctx.root, main)
    section = None if why else selector_check.seam_section(text)
    if section is None:
        raise Hold(
            f"extra runs: {why or 'AGENTS.md has no `## End-to-end seam` section'}"
        )
    if not extra_runs.named(section):
        return []
    changed = git(["diff", "--name-status", f"{main}...{head}"], cwd=ctx.root)
    prompt = extra_runs.judge_prompt(section, main, head, changed)
    answer = run_judge(ctx, prompt, log, Hold, "extra runs: ")
    commands, why = extra_runs.triggered(answer, section)
    if why:
        raise Hold(f"extra runs: the judge's answer is unreadable: {why} (log {log})")
    commands += [c for c in extra_runs.reported(body, section) if c not in commands]
    say(f"extra runs owed: {'; '.join(commands) or 'none'}")
    return commands


def vouched(ctx, main, head, command, body):
    """The counts `selector_check.py extra-ran` reads for `command` at `head`
    in the PR body, else `None`: only the caller's skip makes them count."""
    out = subprocess.run(
        [
            sys.executable,
            SELECTOR_CHECK,
            "extra-ran",
            "--head",
            head,
            "--command",
            command,
            "--root",
            ctx.root,
            "--rev",
            main,
        ],
        input=body or "",
        capture_output=True,
        text=True,
    )
    return None if out.returncode else out.stdout.strip() or None


def extra_run(ctx, head, main, command, log, pr):
    """One extra run on `head` merged into `main`, named in a PR comment when
    it passes. Red is a `DrainError` and `DEFER_EXIT` a `Deferred`, as the
    per-change run's are. A comment that cannot be posted is said, never a
    reason to fail a run that passed."""
    cmd = (
        f"export TESTS_JOBS={seam_jobs()}; "
        f"printf '{RUNNING}%s\\n' {shlex.quote(command)}; sh -c {shlex.quote(command)}"
    )
    run_on_merged(ctx, "extra run", cmd, log, head, main)
    try:
        ctx.tracker.comment(
            pr,
            f"extra run passed: {command} (on {head} merged into {ctx.default} {main})",
        )
    except tracker.TrackerError as exc:
        say(f"extra run comment not posted: {command}: {one_line(exc, 150)}")


def seam_failure(log):
    """What a failed `seam` run's log says failed: the resolver's reason, the
    per-change command that ran, or `None` when neither got that far (a
    conflict, an install), whose own error then stands."""
    try:
        with Path(log).open(errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    for line in lines:
        if line.startswith(UNDECLARED):
            return "the repo declares no per-change command: " + line[len(UNDECLARED) :]
    ran = [x[len(RUNNING) :] for x in lines if x.startswith(RUNNING)]
    return f"`{ran[-1]}` failed (output in {log})" if ran else None


def repo_slug(ctx):
    """`owner__name`: the repo as one file-name component."""
    return ctx.repo.replace("/", "__")


def verify_pr(ctx, branch, anchor, kind):
    """The PR's settled view: not draft and CLEAN, waited for rather than
    refused on UNKNOWN or a check still running (`pr_settle.py` has the
    limits), then its closures and the seam."""

    def settle():
        return pr_settle.settle(
            pr_settle.gh_reader(
                branch,
                ctx.repo,
                "number,url,closingIssuesReferences",
                tracker=ctx.tracker,
            ),
            ci=lambda: pr_settle.runs_on_pull_request(ctx.tracker),
        )

    try:
        try:
            view = settle()
        except pr_settle.FailedCheckError as exc:
            if not rerun_failed_checks(ctx, branch, exc):
                raise
            view = settle()  # the one re-run is spent: a second red is the PR's
    except pr_settle.SettleError as exc:
        url = (exc.view or {}).get("url")
        raise DrainError(f"{url} {exc}" if url else str(exc)) from exc
    closed = {r["number"] for r in view["closingIssuesReferences"]}
    if anchor not in closed:
        raise DrainError(f"{view['url']} does not close the anchor #{anchor}")
    if kind == SPEC:  # the spec and its slices are one bundle, whatever their number
        foreign = [
            n for n in sorted(closed - {anchor}) if not is_slice_of(ctx, n, anchor)
        ]
        if foreign:
            raise DrainError(
                f"{view['url']} closes "
                + ", ".join(f"#{n}" for n in foreign)
                + f" which is not a slice of spec #{anchor}"
            )
    else:
        unrecorded = closed - {anchor} - noted(ctx, anchor)
        if unrecorded:
            raise DrainError(
                f"{view['url']} closes "
                + ", ".join(f"#{n}" for n in sorted(unrecorded))
                + f" which no {BUNDLE_NOTE} comment on #{anchor} names"
            )
        if len(closed) > ctx.bundle_max:
            raise DrainError(
                f"{view['url']} closes {len(closed)} tickets, over --bundle-max {ctx.bundle_max}"
            )
    view["closes"] = sorted(closed)
    held = run_hold.reason(view["number"], ctx.repo, ctx.tracker)
    if held:  # asked again at the merge; here so a held PR runs no seam
        raise Deferred(held, view)
    check_merge(ctx, branch, view)
    visual_check(ctx, branch, view)
    return view


# `(repo, head sha)` whose failed checks were re-run: one re-run per head
RERAN_HEADS = set()


RERUN_SETTLE_STATES = {"UNSTABLE", "BLOCKED", "CLEAN"}  # a red check is the only fault
RERUN_WAIT_SECONDS = float(
    os.environ.get("DRAIN_RERUN_WAIT", 120)
)  # how long GitHub may keep showing the failed run; a test sets it low


def rerun_failed_checks(ctx, branch, exc):
    """Re-run the Actions runs behind a failed check, once per head sha (#2403): a
    runner fault (a failed apt fetch) is a red check with no code failure, and
    handing the PR to Chris for it costs a human turn. Then wait until the PR no
    longer reads the old failure, so the caller's settle sees the re-run, not the
    red it replaced. True when a re-run was started; False when the PR has a
    fault besides the red check (a conflict), a failed check has no run to
    re-run, the head was re-run already, or a re-run call failed."""
    runs = exc.failed_runs
    view = exc.view or {}
    key = (ctx.repo, view.get("headRefOid"))
    if (
        not runs
        or not key[1]
        or view.get("mergeStateStatus") not in RERUN_SETTLE_STATES
        or key in RERAN_HEADS  # the worker's retry reads the same red head
    ):
        return False
    read = pr_settle.gh_reader(branch, ctx.repo, tracker=ctx.tracker)
    # `gh run rerun --failed` is refused while the run still has a job going, and
    # `settle` fails on the first red check: wait for the siblings to finish.
    deadline = time.monotonic() + pr_settle.CHECKS_SECONDS
    while pr_settle.classify(read()["statusCheckRollup"])[0]:
        if time.monotonic() >= deadline:
            return False
        time.sleep(pr_settle.POLL_SECONDS)
    try:
        for run_id in runs:
            ctx.tracker.rerun_failed(run_id)
    except tracker.TrackerError as err:
        say(f"re-run of failed checks refused on {view.get('url') or branch}: {err}")
        return False
    RERAN_HEADS.add(key)  # only a re-run that started is the head's one
    say(
        f"re-ran failed checks on {view.get('url') or branch}: "
        f"run {', '.join(map(str, runs))} ({exc})"
    )
    deadline = time.monotonic() + RERUN_WAIT_SECONDS
    while time.monotonic() < deadline:
        if not pr_settle.classify(read()["statusCheckRollup"])[1]:
            break
        time.sleep(pr_settle.POLL_SECONDS)
    return True


def check_merge(ctx, branch, view):
    """`seam` on the PR, then again each time main has moved by the last
    fetch before the merge, as the lane's merge step re-runs on a moved
    base: a check of an older main is no check of the tree the merge
    lands. Main moving under `BASE_CHECKS` checks in a row is a
    `DrainError`."""
    log = str(Path(ctx.log_dir, f"{branch}-seam.log"))
    for _ in range(BASE_CHECKS):
        try:
            checked = seam(
                ctx, view["headRefOid"], log, view["number"], view.get("body")
            )
        except Deferred as exc:
            exc.view = view
            raise
        git(["fetch", "-q", "origin"], cwd=ctx.root)
        if git(["rev-parse", ctx.default], cwd=ctx.root) == checked:
            return
    raise DrainError(
        f"{ctx.default} moved under each of {BASE_CHECKS} merge checks of {view['url']}"
    )


def run_shots(ctx, command, rev, head, out, log):
    """The `Visual` command with `{out}` filled in, in a scratch tree of `rev` (with `head`
    merged in when given), its images going to the empty directory `out`. A failed run is a
    `VisualHold`, whatever its exit status: a `DEFER_EXIT` here defers nothing."""
    shutil.rmtree(out, ignore_errors=True)
    # `out` is absolute: the command runs in a scratch tree that is then deleted
    Path(out).mkdir(parents=True)
    try:
        scratch_run.run_in_scratch_tree(
            ctx.root,
            rev,
            command.replace("{out}", shlex.quote(out)),
            log,
            WALL_CLOCK_SECONDS,
            head=head,
        )
    except scratch_run.ScratchError as exc:
        raise VisualHold(
            f"the screenshot command failed on the {'PR merged into main' if head else 'base'}: {one_line(exc, 200)}"
        ) from exc


def run_judge(ctx, prompt, log, hold=VisualHold, what=""):
    """A headless judge's answer, its prompt and output kept in `log`. A judge
    that fails or times out raises `hold`, its reason opened with `what`."""
    with Path(log).open("w") as out:
        out.write(prompt + "\n\n--- judge output ---\n")
    try:
        code, text = ask_claude(ctx, prompt, log)
    except DrainError as exc:
        raise hold(f"{what}the judge did not answer: {one_line(exc, 150)}") from exc
    if code:
        raise hold(f"{what}the judge exited {code} (log {log})")
    return text


def visual_check(ctx, branch, view):
    """The merge's visual step (#2087), after the seam and before the merge:
    the module docstring says what it does. Anything that goes wrong in it, an
    `OSError` included, is a `VisualHold`, never a retry of the worker."""
    try:
        tickets, head = refs(view["closes"]), view["headRefOid"]
        # No fetch: `check_merge` just confirmed this main is the one the seam ran on.
        main = git(["rev-parse", ctx.default], cwd=ctx.root)
        declared, why = selector_check.visual_of(ctx.root, main)
        if why:
            raise VisualHold(f"the visual declaration cannot be read: {why}")
        if declared is None:
            say(f"visual {tickets}: no visual check declared")
            return
        changed = git(
            ["diff", "--name-only", f"{main}...{head}"], cwd=ctx.root
        ).splitlines()
        if not selector_check.visual_touches(declared, changed):
            say(f"visual {tickets}: no visual path touched")
            return
        out = str(Path(ctx.log_dir, "visual", branch).absolute())
        base_dir, head_dir = str(Path(out, "base")), str(Path(out, "head"))
        log = str(Path(ctx.log_dir, f"{repo_slug(ctx)}-{branch}-visual").absolute())
        run_shots(ctx, declared.command, main, None, base_dir, log + "-base.log")
        run_shots(ctx, declared.command, main, head, head_dir, log + "-head.log")
        pairs = visual.pair_up(base_dir, head_dir)
        if not pairs:
            raise VisualHold(f"the screenshot command wrote no image (looked in {out})")
        said = {p.name: visual.one_sided(p) for p in pairs}
        both = [p for p in pairs if not said[p.name]]
        if both:
            tickets_text = "\n".join(
                f"#{n}: {ticket_text(issue_view(ctx, n, 'body,comments'), TICKET_CHARS)}"
                for n in view["closes"]
            )
            prompt = visual.judge_prompt(
                both, tickets_text, visual.what_changed(view.get("body"))
            )
            judged = run_judge(ctx, prompt, log + "-judge.log")
            said.update(visual.verdicts(both, judged))
        lines = [visual.line(p.name, said[p.name]) for p in pairs]
        say(f"visual {tickets}: " + "; ".join(lines))
        try:
            ctx.tracker.comment(
                view["number"],
                "visual check: "
                + "; ".join(lines)
                + f"\nimages: {base_dir} and {head_dir}",
            )
        except tracker.TrackerError as exc:
            raise VisualHold(
                f"the verdicts could not be recorded on the PR: {one_line(exc, 150)}"
            ) from exc
        held = [
            x
            for p, x in zip(pairs, lines, strict=True)
            if said[p.name].kind != visual.PASS
        ]
        if held:
            raise VisualHold(
                f"visual check: {len(held)} of {len(pairs)} pairs not a pass, images in "
                f"{base_dir} (main) and {head_dir} (the PR): " + "; ".join(held)
            )
    except VisualHold:
        raise
    except (DrainError, OSError) as exc:
        raise VisualHold(str(exc)) from exc


def cleanup_notes(ctx, branch):
    """`merge-cleanup`, closing the worker's pane and removing its workspace; a
    failure is a note, never a reason to build again."""
    try:
        cleanup = subprocess.run(
            ["merge-cleanup", "--repo", ctx.root, branch],
            capture_output=True,
            text=True,
        )
    except OSError as exc:
        return [f"merge-cleanup: {exc}"]
    if cleanup.returncode:
        return [
            "merge-cleanup failed: " + one_line(cleanup.stderr or cleanup.stdout, 150)
        ]
    return []


# What a result is: a PR drain merged (or a commit that landed on main), or a
# close with no PR that no sha stands behind.
MERGED, CLOSED, UNVERIFIED, DEFERRED = "merged", "closed", "unverified", "deferred"
# A spec run that built what it could and idles with no PR because every slice left is
# blocked (#2317): no failed build, no hand-over.
WAITING = "waiting"
LANDED_LABEL, MOOT_LABEL = "(landed on main, no PR)", "moot (closed, no PR)"


def closing_commit(ctx, n):
    """The sha of the commit that closed ticket `n`, `None` when it was closed
    by hand, as read from its last `closed` event. Raises `DrainError` when
    GitHub cannot say."""
    events = asked(ctx.tracker.closed_events, n)
    if not events:
        raise DrainError("it has no closed event")
    if "commit_id" not in events[-1]:
        raise DrainError("its closed event carries no commit_id field")
    return events[-1]["commit_id"]


def closes_commit(ctx, n):
    """The sha of the newest commit on the default branch whose message says
    `Closes #<n>` (or Fixes, Resolves), `None` when there is none. The light
    tier's worker closes by hand when the trailer did not fire, so a close
    with no commit on its event is moot only when no landed commit says it
    closed the ticket either. Raises `DrainError` when git cannot say."""
    pattern = rf"\b(closes|fixes|resolves) #{n}([^0-9]|$)"
    try:
        found = git(
            ["log", "-n1", "--format=%H", "-i", "-E", f"--grep={pattern}", ctx.default],
            cwd=ctx.root,
        )
    except DrainError as exc:
        raise DrainError(
            f"git log on {ctx.default} failed: {one_line(exc, 100)}"
        ) from None
    return found or None


def close_outcome(ctx, n, fetch_failed=""):
    """`(label, sha)` for ticket `n`, closed with no PR: landed on main with
    the commit that closed it, moot when nothing but a hand closed it, or
    unverified with the reason, which carries no sha. An answer that cannot be
    read is never read as either of the others: after a failed fetch (`fetch_failed`
    is its one-line reason) the local main may predate the landing, so an absent
    `Closes` commit is unverified, never moot."""
    try:
        commit = closing_commit(ctx, n)
    except (DrainError, KeyError, TypeError, ValueError) as exc:
        return f"closed, no PR (landing not verified: {one_line(exc, 100)})", None
    if commit is None:
        try:
            commit = closes_commit(ctx, n)
        except DrainError as exc:
            return f"closed, no PR (landing not verified: {one_line(exc, 100)})", None
        if commit:
            return LANDED_LABEL, commit
        if fetch_failed:
            return (
                f"closed, no PR (landing not verified: fetch failed, {fetch_failed})",
                None,
            )
        return MOOT_LABEL, None
    try:
        on_main = shellcmd.git(
            ["merge-base", "--is-ancestor", commit, ctx.default],
            cwd=ctx.root,
            ok=(0, 1),
        )
    except shellcmd.CmdError as exc:
        return (
            f"closed, no PR (landing not verified: could not check closing commit {commit[:8]}: "
            f"{one_line(exc, 80)})"
        ), None
    if on_main.returncode == 1:
        return (
            f"closed, no PR (landing not verified: closing commit {commit[:8]} is not on {ctx.default})",
            None,
        )
    return LANDED_LABEL, commit


def finish_closed(ctx, branch, tickets):
    """The worker closed every ticket and opened no PR: `merge-cleanup` is all
    that is left, the controller's step in a spec run. Each ticket is recorded as
    what closed it (`close_outcome`), never as main's current tip: a ticket
    closed as moot has no landing, and the tip is another ticket's commit.
    One result per distinct outcome; the cleanup note rides on the first."""
    notes, fetch_failed = cleanup_notes(ctx, branch), ""
    try:
        git(["fetch", "-q", "origin"], cwd=ctx.root)
    except DrainError as exc:
        fetch_failed = one_line(exc, 100)
        notes.append(f"fetch failed: {fetch_failed}")
    groups = {}
    for n in sorted(tickets):
        groups.setdefault(close_outcome(ctx, n, fetch_failed), []).append(n)

    def outcome_of(label, sha):
        return MERGED if sha else CLOSED if label == MOOT_LABEL else UNVERIFIED

    results = [
        {
            "tickets": ts,
            "via": label,
            "sha": sha or "",
            "note": "",
            "outcome": outcome_of(label, sha),
        }
        for (label, sha), ts in groups.items()
    ]
    results[0]["note"] = "; ".join(notes)
    return results


def finish(ctx, anchor, branch, view, kind):
    """After the merge: the squash sha, `merge-cleanup`, and the tickets the
    agent claimed that the PR did not close back to the queue. A step that
    fails is a note on a merged PR, never a reason to build again."""
    notes, sha = [], view["headRefOid"]
    try:
        sha = asked(ctx.tracker.pr_view, view["number"], "mergeCommit")["mergeCommit"][
            "oid"
        ]
    except (DrainError, KeyError, TypeError) as exc:
        notes.append(f"squash sha unread, head shown: {one_line(exc, 100)}")
    notes += cleanup_notes(ctx, branch)
    try:
        for n in set(bundle_of(ctx, anchor, kind)) - set(view["closes"]):
            relabel(ctx, n, READY)
    except DrainError as exc:
        notes.append("releasing unclosed tickets failed: " + one_line(exc, 150))
    return [
        {
            "tickets": view["closes"],
            "via": view["url"],
            "sha": sha,
            "note": "; ".join(notes),
            "outcome": MERGED,
            "deploy": deploy_after_merge(ctx, view["before"]),
        }
    ]


# How long a deploy may run, and how many of its last output lines the progress
# file keeps.
DEPLOY_SECONDS = selector_check.DEPLOY_SECONDS
DEPLOY_TAIL = 15


def main_sha(ctx):
    """Current main's sha as last fetched, `None` when git cannot say; it only
    matters to a repo that declares a deploy, so it never fails a bundle."""
    try:
        return git(["rev-parse", ctx.default], cwd=ctx.root)
    except DrainError:
        return None


def deploy_after_merge(ctx, before):
    """`None` when the repo declares no `Deploy` line (#1726); else a dict
    `{command, status, tail, owed, why}`, `why` empty when the deploy exited 0:
    main fast-forwarded in the primary checkout, then the command run there with
    `{before}` (main's sha just before this merge) substituted. `owed` is every
    output line starting with one of the repo's markers, case ignored. A
    section that cannot be read, a checkout that cannot fast-forward, a
    `before` that was unread and a deploy that exits non-zero or passes the
    wall clock all have a `why`, never "no deploy" (class 1). The declaration
    is read from main after the merge, as the seam's command is read from
    current main; a failed fetch is a `why` whether or not the last fetched main
    declares a deploy, since the merged PR may be the one adding the first."""

    def failed(why, command="", status=None):
        return {
            "command": command,
            "status": status,
            "tail": [],
            "owed": [],
            "why": why,
        }

    fetched = None
    try:
        git(["fetch", "-q", "origin"], cwd=ctx.root)
    except DrainError as exc:
        fetched = f"git fetch failed: {one_line(exc, 150)}"
    deploy, why = selector_check.deploy_of(ctx.root, ctx.default)
    if why:
        return failed(f"the deploy declaration cannot be read: {why}")
    if (
        fetched
    ):  # before "no deploy": the stale main may predate the PR's own `Deploy` line
        return failed(
            f"{fetched}, so main was not fast-forwarded and its deploy declaration is unread",
            deploy.command if deploy else "",
        )
    if deploy is None:
        return None
    local = ctx.default.split("/", 1)[-1]  # `ctx.default` is `origin/<branch>`
    try:
        if git(["branch", "--show-current"], cwd=ctx.root) != local:
            return failed(
                f"the primary checkout is not on {local}, so it was not fast-forwarded",
                deploy.command,
            )
        git(["merge", "--ff-only", "-q", ctx.default], cwd=ctx.root)
    except DrainError as exc:
        return failed(
            f"could not fast-forward the primary checkout: {one_line(exc, 150)}",
            deploy.command,
        )
    if before is None:
        return failed(
            "main's sha before the merge was unread, so `{before}` has no value",
            deploy.command,
        )
    command = deploy.command.replace("{before}", before)
    try:
        status, text = scratch_run.run_group(
            ["sh", "-c", command], ctx.root, DEPLOY_SECONDS
        )
    except scratch_run.ScratchError:
        return failed(
            f"timed out after {DEPLOY_SECONDS:g} s (its process group was killed, its output dropped)",
            command,
        )
    except OSError as exc:
        return failed(f"could not start: {one_line(exc, 100)}", command)
    lines = text.splitlines()
    return {
        "command": command,
        "status": status,
        "tail": lines[-DEPLOY_TAIL:],
        "owed": selector_check.owed_lines(deploy, lines),
        "why": f"exited {status}" if status else "",
    }


def say_deploy(result):
    """The deploy's command, exit status and output tail as progress lines,
    and the stop reason when it failed, else `None`."""
    deploy = result.get("deploy")
    if not deploy:
        return None
    outcome = (
        "no exit status" if deploy["status"] is None else f"exit {deploy['status']}"
    )
    say(
        f"deploy {refs(result['tickets'])}: `{deploy['command']}` -> {outcome}"
        + (f"  ({deploy['why']})" if deploy["why"] else "")
    )
    for line in deploy["tail"]:
        say(f"deploy output: {line}")
    return (
        f"deploy {deploy['why']} after merging {result['via']} ({refs(result['tickets'])})"
        if deploy["why"]
        else None
    )


def resume(ctx, agent, spec=None):
    """Prompt an idle worker once to continue or say what blocks it, and say so
    (#1710, #2151). `spec` is the spec number when the worker is a spec run."""
    kind, missing = (SPEC, "integration PR") if spec else (TICKET, "PR")
    prompt_agent(
        ctx,
        agent,
        f"Unattended drain, no controller: you are idle with no {missing}. "
        f"{FINISH[kind]}. {NO_PR_STEP} Send no messages.",
    )
    say(
        f"resumed: {agent} was idle with no {missing}; sent it one prompt and "
        "restarted the idle grace"
    )


def resume_slices(ctx, spec, slices):
    """Prompt each idle slice worker with no PR, before its stale spec run is, which is once
    (#2350): a background command it waits on may be hung, or have ended with its notice
    lost, and the spec run cannot tell. A slice whose PR already merged into `spec-<n>` is
    left alone, its ticket staying claimed until the integration PR. A look or a prompt
    that fails is said and costs the spec run nothing."""
    for n in slices:
        agent = agent_name(ctx, n, TICKET)
        try:
            if agent_status(agent) not in IDLE or open_pr(ctx, branch_of(n, TICKET)):
                continue
            if n in asked(frontier.fetch_landed, ctx.tracker, branch_of(spec, SPEC)):
                continue
            prompt_agent(ctx, agent, SLICE_PROMPT)
        except (DrainError, DrainStop) as exc:
            say(f"not resumed: {agent}: {one_line(exc, 150)}")
            continue
        say(f"resumed: {agent} was an idle slice worker with no PR; sent it one prompt")


SLICE_PROMPT = (
    "Unattended drain: you are idle with no PR and your spec run is waiting on you. A "
    "background command you were waiting on may be hung, or have ended without a notice: "
    "read its output, stop it if it is hung, and finish /implement for your ticket, "
    "reporting to your controller as your brief says."
)


# What a worker with no PR yet is told to finish, by anchor kind.
# Said once, after FINISH, in the words of `implement/SKILL.md` § Control (#2227): drain merges
# a PR unattended, so a step the ticket asks for and the worker cannot do must mean no PR.
NO_PR_STEP = (
    "When a step the ticket asks for was denied, needs Chris's go-ahead or cannot run now, "
    "put no PR up: commit what you have, say in one line what blocks it, and go idle."
)
FINISH = {
    TICKET: "Finish /implement for your tickets now: the build, § Review and the PR "
    "(light tier: land the change)",
    SPEC: "Finish /implement-spec for this spec now: the slices, the spec-level review "
    "and the integration PR",
}


def nudge_text(reason, pr_up, kind):
    head = "Unattended drain, no controller: "
    if pr_up:
        return (
            head
            + f"the PR is up but drain's check of it failed: {reason} Fix that, push to the PR branch, "
            "and send no messages."
        )
    finish = FINISH[SPEC if kind == SPEC else TICKET]
    return (
        head
        + f"the PR is not up yet ({reason}). {finish}. {NO_PR_STEP} Send no messages."
    )


def nudge(ctx, agent, branch, reason, kind):
    """Prompt the worker with why the first try failed and wait for it to start
    working, so the next look at it is not the idle it was in before the prompt."""
    prompt_agent(ctx, agent, nudge_text(reason, bool(open_pr(ctx, branch)), kind))


def prompt_agent(ctx, agent, text):
    """Send `text` to `agent` through herdr and wait for it to start working or block."""
    if agent_status(agent) is None:
        raise WorkerGone(f"the worker {agent} is gone; nothing to prompt")
    code, out = run_group(
        [
            "herdr",
            "agent",
            "prompt",
            agent,
            text,
            "--wait",
            "--until",
            "working",
            "--until",
            "blocked",
            "--timeout",
            "30000",
        ],
        ctx.root,
        60,
    )
    if code:
        raise DrainError(f"herdr agent prompt {agent} failed: {one_line(out, 150)}")


def say(text):
    """One progress line, flushed: `job-run` copies drain's stdout into the run's
    progress file, and a buffered line would reach it only at exit."""
    print(text, flush=True)


def title_of(ctx, n):
    try:
        return one_line(issue_view(ctx, n, "title")["title"], 100)
    except (DrainError, KeyError, TypeError):
        return "(title unread)"


def announce(ctx, anchor, tickets, kind):
    """The `bundle started:` line: every ticket with its title and the worker's
    herdr pane, said the moment the bundle's worker exists."""
    say(
        "bundle started: "
        + "; ".join(f"#{n} {title_of(ctx, n)}" for n in tickets)
        + f"  pane {agent_name(ctx, anchor, kind)}"
    )


def no_pane_no_pr(ctx, agent, branch):
    """Whether a resumed spec run has no pane and no open PR. A look that fails (herdr, `gh`)
    stops the drain: it is the environment's, and a bundle that cannot be looked at is neither
    restarted nor handed to Chris (#2131)."""
    try:
        return agent_status(agent) is None and not open_pr(ctx, branch)
    except DrainError as exc:
        raise DrainStop(str(exc)) from exc


def chris_lines(ctx, branch, view):
    """The merge, deploy and cleanup lines of a PR handed to Chris to merge
    (`implement/SKILL.md` § The merge, the one exception)."""
    root = shlex.quote(ctx.root)
    return (
        "Nothing failed, the merge is yours: "
        f"`! gh pr merge {view['number']} --repo {ctx.repo} --squash "
        f"--match-head-commit {view['headRefOid']}` then "
        f"`! cd {root} && git pull --ff-only && python3 "
        "~/.agents/skills/implement/selector_check.py deploy --root . "
        f"--before {view['before']}` then "
        f"`! cd {root} && merge-cleanup --repo {root} {branch}`"
    )


def work(ctx, anchor, others, resumed, started, kind):
    """`([result, ...], None)` or `(None, the second failure's one-line reason)`;
    appends the bundle's tickets to `started` once its worker exists.
    Attempt 1 starts the worker (a resumed bundle finds it or its PR already
    there); attempt 2 prompts the same worker with the first failure's reason,
    since its workspace exists and a second dispatch would refuse it."""
    branch, agent, reason, bundle = (
        branch_of(anchor, kind),
        agent_name(ctx, anchor, kind),
        "",
        [anchor],
    )
    resumed_agents = set()
    if kind == SPEC:  # its idle pane is this drain's own, and holds no merge of it
        run_hold.own(agent)
    # The worker's branch and agent are named for the lowest ticket in the
    # bundle, so every ticket bundled with the anchor is a higher number.
    others = [t for t in others if t[0] > anchor]
    for attempt in (1, 2):
        try:
            if attempt == 2:
                nudge(ctx, agent, branch, reason, kind)
            elif not resumed:
                if kind == TICKET:  # a spec's slices are its bundle: nothing to choose
                    bundle, why = choose_bundle(
                        ctx,
                        anchor,
                        others,
                        str(Path(ctx.log_dir, f"{repo_slug(ctx)}-{branch}-choose.log")),
                    )
                    if why:
                        asked(
                            ctx.tracker.comment,
                            anchor,
                            status(f"{CHOOSER_NOTE} #{anchor} alone: {why}"),
                        )
                    asked(
                        ctx.tracker.comment,
                        anchor,
                        status(
                            f"{BUNDLE_NOTE} {' '.join(str(n) for n in bundle)} {count_note(len(others))}"
                        ),
                    )
                try:
                    dispatch(ctx, bundle, kind)
                except (ReadFailed, DrainStop, DrainError):
                    withdraw_anchor(ctx, anchor)  # a no-op when the dispatch claimed it
                    raise
            elif (
                kind == SPEC
                and attempt == 1
                and Path(workspace_of(ctx, branch)).is_dir()
                and no_pane_no_pr(ctx, agent, branch)
            ):
                # a stopped drain closed this run's pane and kept its workspace (#2131)
                say(f"resuming: #{anchor} spec run restarted in its kept workspace")
                dispatch(ctx, [anchor], kind, resume=True)
            tickets = [anchor] + (sorted(noted(ctx, anchor)) if kind == TICKET else [])
            if attempt == 1:
                announce(ctx, anchor, tickets, kind)
                started[:] = tickets
            if (
                wait_for_worker(
                    ctx,
                    branch,
                    agent,
                    tickets,
                    spec=anchor if kind == SPEC else None,
                    resumed=resumed_agents,
                )
                == "closed"
            ):
                if (
                    kind == SPEC
                ):  # a slice its run released is open, and is no part of the record
                    tickets[:] = [
                        n
                        for n in tickets
                        if issue_view(ctx, n, "state")["state"].lower() == "closed"
                    ]
                return finish_closed(ctx, branch, tickets), None
            view = verify_pr(ctx, branch, anchor, kind)
            view["before"] = main_sha(
                ctx
            )  # `{before}` of the deploy (#1726), read as the seam's check last left it
            try:
                pr_settle.merge(
                    pr_settle.gh_reader(view["number"], ctx.repo, tracker=ctx.tracker),
                    pr_settle.gh_merger(view["number"], ctx.repo, tracker=ctx.tracker),
                    view["headRefOid"],
                    ci=lambda: pr_settle.runs_on_pull_request(ctx.tracker),
                    hold=functools.partial(
                        run_hold.reason, view["number"], ctx.repo, ctx.tracker
                    ),
                )
            except pr_settle.BusyError as exc:
                raise Deferred(exc.line, view) from exc
            except pr_settle.OneWayError as exc:
                raise DoorHold(
                    f"{view['url']} {exc}. {chris_lines(ctx, branch, view)}"
                ) from exc
            except pr_settle.SettleError as exc:
                raise DrainError(f"{view['url']} {exc}") from exc
        except Deferred as exc:
            return [defer(ctx, tickets, exc)], None
        except Waiting as exc:
            return [
                {"tickets": [anchor], "blockers": exc.blockers, "outcome": WAITING}
            ], None
        except DrainError as exc:
            reason = one_line(
                exc,
                VISUAL_REASON_CHARS
                if isinstance(exc, (VisualHold, DoorHold))
                else REASON_CHARS,
            )
            if not started:  # a failure before the announce (a dispatch that failed after the claim): the bundle was still worked
                announce(ctx, anchor, bundle, kind)
                started[:] = bundle
            # no second try for an `IdleAfterResume` (the resume was one, or the worker is
            # blocked on a dialog) and a `Hold` is nothing the worker can fix
            if isinstance(exc, (IdleAfterResume, Hold)):
                return None, DoorReason(reason) if isinstance(exc, DoorHold) else reason
        else:
            return finish(ctx, anchor, branch, view, kind), None
    return None, reason


def defer(ctx, tickets, exc):
    """The `DEFERRED` result of a PR whose seam deferred it: the PR, its
    worker and its claims are left as they are, and its one `deferred:` note
    is posted or brought up to date. A note that cannot be posted is said in
    the result, never a reason to fail the build."""
    view, note = exc.view, ""
    try:
        ctx.tracker.upsert_comment(
            view["number"], DEFERRED_NOTE, f"{DEFERRED_NOTE} {exc.line}"
        )
    except tracker.TrackerError as err:
        note = f"note not posted: {one_line(err, 150)}"
    return {
        "tickets": tickets,
        "via": view["url"],
        "line": exc.line,
        "note": note,
        "pr": view["number"],
        "outcome": DEFERRED,
    }


def hand_to_chris(ctx, anchor, reason, kind):
    branch = branch_of(anchor, kind)
    closed = [stop_worker(agent_name(ctx, anchor, kind))]
    unread = ""
    try:
        bundle = bundle_of(ctx, anchor, kind)
    except (
        DrainError
    ) as exc:  # a slice that cannot be placed is said, never dropped (#2302)
        if kind != SPEC:
            raise
        bundle = [anchor]
        unread = (
            f" Its claimed tickets could not be read ({one_line(exc, 150)}): "
            "any still in-progress were not handed over, so check them by hand."
        )
    if (
        kind == SPEC
    ):  # the spec run's slice workers would otherwise keep working with nobody to merge them
        closed.extend(stop_worker(agent_name(ctx, n, TICKET)) for n in bundle[1:])
    pane = (
        "its worker's pane is closed"
        if all(closed)
        else "herdr could not close its worker's pane, so the worker may still be running: "
        "check it by hand"
    )
    for n in bundle:
        relabel(ctx, n, HUMAN, also_remove=[READY])  # one state label, not two
        asked(
            ctx.tracker.comment,
            n,
            status(
                f"{HANDED_NOTE} this ticket (bundle {refs(bundle)}). "
                f"Last failure: {reason} The worktree {branch} is kept for inspection and {pane}; "
                "drain skips this ticket until that worktree is removed." + unread
            ),
        )
    return bundle


Result = collections.namedtuple(
    "Result", "merged closed handed deferred stop ended passed unread waiting"
)


def survey(ctx, retry=True):
    """`(queue, waiting, stranded, candidates, passed, behind)`: one read of the queue.
    `candidates` is the queue's tickets that may anchor a bundle; `passed`
    also names the queued ones whose workspace is kept; `behind` is `read_queue`'s."""
    queue, waiting, stranded, passed, behind = read_frontier(ctx, retry)
    candidates = anchors(ctx, queue)
    kept = sorted({t[0] for t in queue} - {t[0] for t in candidates})
    return (
        queue,
        waiting,
        stranded,
        candidates,
        passed + [(n, "workspace kept") for n in kept],
        behind,
    )


def say_unresolved(ctx, prog, passed):
    """Once per drain, before its first bundle: one `unresolved at start:` line per ready
    ticket `passed` holds as unresolved, with the same reason its `passed over:` line gives."""
    if prog.preflight:
        return
    prog.preflight = True
    for n, why in passed:
        if why.startswith(UNRESOLVED):
            say(f"unresolved at start: #{n} {title_of(ctx, n)}  {why}")


def preflight_for_resume(ctx, prog):
    """A resumed bundle starts before any queue read, so the preflight reads the queue
    itself first. A failed read is said, never taken for an empty list."""
    if prog.preflight:
        return
    try:
        queue, waiting, _, passed, _ = read_frontier(ctx, retry=False)
    except DrainError as exc:
        prog.preflight = True
        say(f"unresolved at start: not read ({one_line(exc, 150)})")
        return
    prog.seen = (
        queue,
        waiting,
        passed,
    )  # a stop during this bundle still names what was read
    say_unresolved(ctx, prog, passed)


def say_waiting(waiting):
    for spec in waiting:
        say(
            f"waiting: ready slices of spec #{spec}, which drain cannot start (it is not "
            "ready-for-agent, is claimed, or is blocked)"
        )


class Progress:
    """What one drain has done and seen so far: the state `next_anchor` and
    `record_bundle` read and write, so the loop body holds none of it."""

    def __init__(self, want):
        self.merged, self.closed, self.handed = [], [], []
        # anchor -> its `DEFERRED` result, while its PR waits. Its anchor stays in `ended` until
        # another bundle has been worked, so the deferred PR is tried once per such bundle (#2035).
        self.deferred = {}
        # the `WAITING` results: spec runs idle on blocked slices, kept resumable (#2317)
        self.waiting = []
        # anchor -> why `implement-dispatch` could not read GitHub for it: left out of the pick
        # until another bundle has ended, so a ticket the read failed on is tried again later
        # in the run, never in a loop (#2133)
        self.skipped = {}
        self.failures, self.done, self.want = 0, 0, want
        self.preflight = False  # the `unresolved at start:` lines are out
        self.started = []  # the tickets of a bundle whose start line is out and whose end line is not
        self.told = set()  # stranded slices already named this drain
        # the anchors this drain has taken up: added before `work()`, so none is taken twice, bar a
        # deferred one `record_bundle` releases after another bundle has ended
        self.ended = set()
        self.cause, self.seen = (
            None,
            None,
        )  # the cause the drain ended on, and the last queue read `(queue, waiting, passed)`


# The cause a drain ends on when every startable ticket was passed over because
# `implement-dispatch` could not read GitHub for it: none of them was judged.
READ_FAILED_CAUSE = "dispatch could not read GitHub"


def next_anchor(ctx, prog):
    """`(anchor, kind, resumed, others)` for the next bundle, or `None` when the
    queue holds nothing startable (`prog.cause` then says which). A resumable
    anchor comes first; otherwise the queue is read, `--anchor` is put first and
    the head is noted."""
    while True:
        taken = resumable(ctx, prog.ended | set(prog.skipped))
        if taken is not None:
            preflight_for_resume(ctx, prog)
            anchor, kind = taken
            return anchor, kind, True, []
        queue, waiting, stranded, candidates, passed, _ = survey(ctx)
        prog.seen = (queue, waiting, passed)
        say_unresolved(ctx, prog, passed)
        startable = {
            c[0] for c in candidates
        }  # a kept workspace is no anchor and no clump member
        for n, why in stranded:
            if n not in prog.told:  # every exit names them, once
                prog.told.add(n)
                say(f"stranded: #{n}, {why}")
        unread = bool(candidates) and all(c[0] in prog.skipped for c in candidates)
        candidates = [c for c in candidates if c[0] not in prog.skipped]
        if not candidates:
            say_waiting(waiting)
            if not queue:
                prog.cause = "queue empty"
            elif unread:
                prog.cause = READ_FAILED_CAUSE
            else:
                prog.cause = "no startable ticket"
            prog.seen = (queue, [], passed)  # named just above
            return None
        if prog.want:
            if not any(t[0] == prog.want for t in candidates):
                raise DrainStop(
                    f"--anchor #{prog.want} left the ready queue before drain reached it"
                )
            candidates = put_first(
                candidates, prog.want
            )  # `drain` clears it once dispatched
        anchor, _, kind = candidates[0]
        others = [
            (n, title)
            for n, title, k in queue
            if k == TICKET and n != anchor and n in startable
        ]
        if note_anchor(ctx, anchor, kind):
            return anchor, kind, False, others
        if anchor == prog.want:
            raise DrainStop(
                f"--anchor #{anchor} could not be claimed (taken, closed or no longer "
                "ready) before drain reached it"
            )


def record_bundle(ctx, prog, anchor, kind, results, reason):
    """Say how the bundle ended and file it: its results as merged or closed, or,
    when it failed, hand it to Chris. Returns the stop reason when the failures
    in a row reach the limit, else `None`. A deferred bundle counts toward no
    limit and leaves the failure count alone; any other outcome releases every
    deferred PR to be tried again."""
    if results and results[0]["outcome"] == DEFERRED:
        result = results[0]
        say(
            f"bundle ended: {refs(result['tickets'])}  deferred: {result['line']}"
            + (f" ({result['note']})" if result["note"] else "")
        )
        prog.started.clear()
        prog.deferred[anchor] = result
        return None
    prog.deferred.pop(anchor, None)
    prog.ended -= set(prog.deferred)
    if results and results[0]["outcome"] == WAITING:
        # a bundle worked, so it counts toward `--once` and `--max`; it is no failure, so the
        # streak resets, and its workspace is kept for the next drain to resume
        result = results[0]
        say(
            f"bundle ended: {refs(result['tickets'])}  waiting on {refs(result['blockers'])} "
            "(its spec run is idle and every slice left is blocked; workspace kept, resumable)"
        )
        prog.started.clear()
        prog.waiting.append(result)
        prog.done, prog.failures = prog.done + len(result["tickets"]), 0
        return None
    if results:
        for result in results:
            if result["outcome"] == MERGED:
                say(
                    f"bundle ended: {refs(result['tickets'])}  merged  {result['via']}  {result['sha']}"
                )
            else:
                say(f"bundle ended: {refs(result['tickets'])}  {result['via']}")
            (prog.merged if result["outcome"] == MERGED else prog.closed).append(result)
        prog.started.clear()
        prog.done, prog.failures = (
            prog.done + sum(len(r["tickets"]) for r in results),
            0,
        )
        # A failed deploy stops the run after the merges already made (#1726).
        stops = [say_deploy(result) for result in results]
        return next((stop for stop in stops if stop), None)
    bundle = hand_to_chris(ctx, anchor, reason, kind)
    say(f"bundle ended: {refs(bundle)}  handed to Chris: {reason}")
    prog.started.clear()
    prog.handed.append((bundle, reason))
    prog.done = prog.done + len(bundle)
    prog.failures = 0 if isinstance(reason, DoorReason) else prog.failures + 1
    return consecutive_failure_stop(ctx, prog.failures)


def drain(ctx, limit, limit_name):
    """`Result`: what merged, what closed with no PR, what was handed over,
    the stop reason or `None`, the cause the drain ended on, and the ready tickets it
    passed over as `[(number, why)]`. `passed` is `None` when no queue could be
    read for it, and `unread` then says why. `limit` counts tickets;
    `limit_name` is how a reached limit is worded, e.g. `--max 3`. Each pass of
    the loop picks an anchor, works its bundle and records the result."""
    prog, stop = Progress(ctx.want), None
    try:
        if prog.want:  # refuse before any work, and not only when the loop gets there
            queue, waiting, _, candidates, passed, behind = survey(ctx)
            prog.seen = (queue, waiting, passed)
            say_unresolved(ctx, prog, passed)
            refuse_behind(prog.want, behind)
            if not any(t[0] == prog.want for t in candidates) and dict(passed).get(
                prog.want, ""
            ).startswith(HELD_SPEC_REASONS):
                raise DrainError(
                    f"--anchor #{prog.want} is passed over: {dict(passed)[prog.want]}"
                )
            put_first(candidates, prog.want)
        while prog.done < limit:
            pick = next_anchor(ctx, prog)
            if pick is None:
                break
            anchor, kind, resumed, others = pick
            prog.ended.add(anchor)
            try:
                results, reason = work(ctx, anchor, others, resumed, prog.started, kind)
            except ReadFailed as exc:
                if (
                    anchor == prog.want
                ):  # the wanted ticket is not swapped for another (#2301)
                    raise DrainStop(
                        f"--anchor #{anchor} could not be dispatched: {exc}"
                    ) from None
                prog.skipped[anchor] = str(exc)
                prog.ended.discard(
                    anchor
                )  # never worked: the exit's passed-over list names it
                say(
                    f"passed over: #{anchor} {exc}  (tried again after the next bundle)"
                )
                continue
            prog.skipped.clear()
            if anchor == prog.want:
                prog.want = (
                    None  # dispatched: it is the first bundle `--anchor` asked for
                )
            stop = record_bundle(ctx, prog, anchor, kind, results, reason)
            if stop:
                break
        else:
            prog.cause = f"{limit_name} reached"
        if prog.cause == READ_FAILED_CAUSE and not (
            prog.merged or prog.closed or prog.handed or prog.deferred or prog.waiting
        ):  # nothing was judged or built: not an empty queue
            stop = (
                "every ready ticket's dispatch could not read GitHub for it: "
                + "; ".join(f"#{n} {why}" for n, why in prog.skipped.items())
            )
    except (
        DrainStop,
        DrainError,
    ) as exc:  # a refusal or a tracker failure, said as it is
        stop = str(exc)
    except Exception as exc:  # the summary of what landed must still print
        stop = f"unexpected {type(exc).__name__}: {one_line(exc)}"
    if prog.started:
        say(f"bundle ended: {refs(prog.started)}  stopped: {stop}")
    if stop:
        prog.cause = "stopped"
    drop_settled_deferred(ctx, prog)
    return Result(
        prog.merged,
        prog.closed,
        prog.handed,
        list(prog.deferred.values()),
        stop,
        prog.cause,
        *passed_at_exit(ctx, prog),
        prog.waiting,
    )


def drop_settled_deferred(ctx, prog):
    """Forget each deferred PR that is no longer open (merged or closed by hand
    mid-drain), so the summary lists only PRs still waiting. A PR whose state
    cannot be read stays listed: an unread answer is never "settled"."""
    for anchor, result in list(prog.deferred.items()):
        try:
            state = asked(ctx.tracker.pr_view, result["pr"], "state")["state"]
        except (DrainError, KeyError, TypeError):
            continue
        if str(state).upper() != "OPEN":
            del prog.deferred[anchor]


def passed_at_exit(ctx, prog):
    """`(passed, unread)`: the ready tickets this drain passed over, read fresh at
    an exit that left work behind (a limit, or no queue read yet) so a list
    from the start of an hours-long drain is not reported as current; a stopped
    drain, whose environment may be failing, keeps its last read. Ready tickets
    this drain never started carry the cause as their reason."""
    cause, seen = prog.cause, prog.seen
    worked = (
        set(prog.ended)
        | {n for r in prog.merged + prog.closed for n in r["tickets"]}
        | {n for b, _ in prog.handed for n in b}
    )
    fresh = cause != "stopped" and (seen is None or cause.endswith("reached"))
    unread = None
    if fresh:
        try:
            queue, waiting, _, _, passed, _ = survey(ctx, retry=False)
        except DrainError as exc:
            seen, unread = (
                None,
                f"not read (the queue could not be listed at exit: {one_line(exc, 150)})",
            )
        else:
            seen = (queue, waiting, passed)
    if seen is not None:  # specs the loop's own break did not already name
        say_waiting(seen[1])
    if seen is None:
        return (
            None,
            unread or "not read (the drain stopped before the queue was listed)",
        )
    queue, _, passed = seen
    listed = {n for n, _ in passed}
    skipped = prog.skipped
    return passed + [
        (
            n,
            f"dispatch could not read GitHub for it: {skipped[n]}"
            if n in skipped
            else f"ready, not started ({cause})",
        )
        for n, _, _ in queue
        if n not in worked and n not in listed
    ], None


def summary(result):
    """The result lines, `passed over:` for each ready ticket left, and the
    closing `ended:` line. It is not a `stopped:` line and does not change the
    exit code."""
    lines = []
    if result.merged:
        lines.append("merged:")
        for m in result.merged:
            lines.append(
                f"  {refs(m['tickets'])}  {m['via']}  {m['sha']}"
                + (f"  ({m['note']})" if m["note"] else "")
            )
            lines += [
                f"    deploy: {x}" for x in (m.get("deploy") or {}).get("owed", [])
            ]
    if result.closed:
        lines += ["closed, no PR:"] + [
            f"  {refs(m['tickets'])}  {m['via']}"
            + (f"  ({m['note']})" if m["note"] else "")
            for m in result.closed
        ]
    if result.handed:
        lines += ["handed to Chris:"] + [f"  {refs(b)}  {r}" for b, r in result.handed]
    if result.deferred:
        lines += ["deferred:"] + [
            f"  {refs(d['tickets'])}  {d['via']}  {d['line']}" for d in result.deferred
        ]
    if result.waiting:
        lines += ["spec runs waiting on blockers:"] + [
            f"  {refs(w['tickets'])}  waiting on {refs(w['blockers'])}"
            for w in result.waiting
        ]
    if result.stop:
        lines.append(f"stopped: {result.stop}")
    if not (
        result.merged
        or result.closed
        or result.handed
        or result.deferred
        or result.waiting
        or result.stop
    ):
        lines.append("nothing to drain")
    if result.passed is None:
        lines.append(f"passed over: {result.unread}")
    else:
        lines += [f"passed over: #{n} {why}" for n, why in result.passed]
    lines.append(f"ended: {result.ended}")
    return "\n".join(lines)


def positive(text):
    if int(text) < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return int(text)


def main(argv):
    parser = argparse.ArgumentParser(
        description="work the ready-for-agent queue, one bundle at a time"
    )
    parser.add_argument("--repo", default=".", help="the repo's primary checkout")
    parser.add_argument("--once", action="store_true", help="one bundle, then stop")
    parser.add_argument(
        "--max", type=positive, default=None, help="stop after this many tickets"
    )
    parser.add_argument("--bundle-max", type=positive, default=BUNDLE_MAX)
    parser.add_argument(
        "--anchor",
        type=positive,
        default=None,
        help="start the first bundle from this ticket, not the oldest ready one",
    )
    args = parser.parse_args(argv)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        # The primary checkout, even when --repo is a linked worktree: workers,
        # their herdr agent names and `merge-cleanup` are all keyed on it.
        common = git(
            ["rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=args.repo
        )
        root = str(Path(common).parent)
        repo = origin_slug(root)
        issues = tracker.GhTracker(repo)
        login = asked(issues.viewer_login)
        try:
            owned = owners.is_owned(repo.split("/")[0], login)
        except owners.OwnersError as exc:
            raise DrainError(
                f"{repo}: {exc}; drain only runs on the caller's own repos"
            ) from exc
        if not owned:
            raise DrainError(
                f"{repo} is not owned by {login} nor on the owned-owners list; "
                "drain only runs on the caller's own repos"
            )
        default = shellcmd.default_branch(root)
        log_dir = os.environ.get("DRAIN_LOG_DIR") or str(
            Path("~/.cache/drain").expanduser()
        )
        Path(log_dir).mkdir(parents=True, exist_ok=True)
    except (DrainError, shellcmd.CmdError) as exc:
        print(f"drain.py: {exc}", file=sys.stderr)
        return 1
    limit = 1 if args.once else (args.max or sys.maxsize)
    limit_name = "--once" if args.once else f"--max {args.max}"
    with run_hold.drain_mark():  # a machinery merge elsewhere waits on this drain
        run_ = drain(
            Ctx(root, repo, default, log_dir, args.bundle_max, args.anchor, issues),
            limit,
            limit_name,
        )
    say(summary(run_))
    return 1 if run_.stop else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
