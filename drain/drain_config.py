"""Names, env knobs and limits the `drain_*` modules share; a knob only one step reads
sits with that step."""

import collections
import os
import re
import sys
from pathlib import Path

for _dir in ("drain", "implement-spec", "implement", "common"):
    sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / _dir))

import frontier

READY, HUMAN, CLAIMED = "ready-for-agent", "ready-for-human", frontier.CLAIMED_LABEL
NEEDS_INFO = "needs-info"
# What opens the reason `barren_specs` / `human_held_specs` / `--backend agy` give a spec `read_queue` passed over.
SPEC_AGY_REASON = "spec runs are not supported on --backend agy"
HELD_SPEC_REASONS = (
    "spec with no dispatchable slice",
    "slice #",
    "slices #",
    SPEC_AGY_REASON,
)
ANCHOR_NOTE, BUNDLE_NOTE, HANDED_NOTE = (
    "drain anchor:",
    "drain bundle:",
    "drain could not land",
)
# Posted when a dispatch claimed nothing after `note_anchor`'s note: the note is then no claim
# of drain's, and `resumable` must not take a ticket a hand dispatch claims later.
WITHDRAWN_NOTE = "drain anchor withdrawn:"
CHOOSER_NOTE = "drain chooser:"  # never `BUNDLE_NOTE`: its digits would read as tickets
# The count a `drain bundle:` note ends with, which is not a ticket.
# `count_note` writes it and `CANDIDATES` strips it: change the two together.
CANDIDATES = re.compile(r"\(of \d+ candidates\)")
# The hidden line every issue comment of drain's ends with. A comment ending in it
# is skipped (`implement/SKILL.md` § The brief), so a status note never reads as
# ticket text on the next run.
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
# The merge command's "not now" exit, sysexits.h's `EX_TEMPFAIL`.
DEFER_EXIT = 75
MAX_CONSECUTIVE_FAILURES = 2


# The bundle chooser's cap, as `ulimit -v 32G` (address space, not resident
# memory, hence generous), and the wall clock for a worker to finish and for
# the seam. TERM and ctrl-C kill a subprocess's whole group; SIGKILL of drain
# kills only the chooser itself (PR_SET_PDEATHSIG). A worker is a subagent of
# the host session, which drain never kills.
MEMORY_CAP_BYTES = 32 << 30
WALL_CLOCK_SECONDS = 3 * 60 * 60
# Never a permission-skipping flag: the bundle chooser runs in the mode the
# harness already trusts for unattended work. (A worker's own mode is
# `implement-dispatch`'s.)
PERMISSION_MODE = "auto"
# How the wait on a worker is paced. Test hooks, not options. The grace is long
# because an idle worker with no PR is usually waiting on a reviewer, and one
# such wait took 22 minutes.
POLL_SECONDS = float(os.environ.get("DRAIN_POLL_SECONDS", 15))
IDLE_GRACE_SECONDS = float(os.environ.get("DRAIN_IDLE_GRACE_SECONDS", 30 * 60))
CHOOSER_SECONDS = float(os.environ.get("DRAIN_CHOOSER_SECONDS", 15 * 60))
EXCERPT_CHARS = 400
TICKET_CHARS = 1500
# The longest one-line reason a failed bundle keeps; a visual hold's is longer, since it
# names two image directories and the judge's lines.
REASON_CHARS, VISUAL_REASON_CHARS = 300, 1500
# How long an empty queue read waits before it is read once more: GitHub's label
# listing lags a relabel by about 30 s, so a ticket readied just before the drain
# starts is not listed yet.
FRONTIER_RETRY_SECONDS = float(os.environ.get("DRAIN_FRONTIER_RETRY_SECONDS", 45))
HERDR_SECONDS = float(os.environ.get("DRAIN_HERDR_SECONDS", 30))
JOBS_DIR = os.environ.get(
    "DRAIN_JOBS_DIR", str(Path("~/.cache/agent-jobs").expanduser())
)
# How old a worker's background shell may be and still count as live work: the 10-minute
# per-test-file limit of the repo whose run hung. An older one is as good as hung, so the
# idle grace runs.
BACKGROUND_SHELL_SECONDS = 10 * 60
# What the harness's command line for a Bash tool shell carries: it sources its snapshot.
SHELL_MARKER = b"/shell-snapshots/snapshot-"
IDLE = ("idle", "done")
# `blocked` is a permission or question dialog nobody here can answer.
STALLED = ("blocked",)
# Consecutive failed looks at a worker (a `gh` or `herdr` call) before the wait
# gives up, so one transient error is not a failed build or a stopped drain.
LOOK_ERRORS = 5
CLAUDE, AGY = "claude", "agy"
BACKENDS = (CLAUDE, AGY)
AGY_JUDGE_MODEL = "gemini-helium-high"
AGY_HOST_MODEL = (
    os.environ.get("DRAIN_AGY_HOST_MODEL", "").strip() or "gemini-helium-high"
)


def backend_of(ctx):
    """`ctx`'s backend (`CLAUDE` or `AGY`), defaulting to `CLAUDE` on test doubles."""
    return getattr(ctx, "backend", CLAUDE)


def default_backend():
    """`agy` when `ANTIGRAVITY_AGENT` is non-empty, else `claude`."""
    return AGY if os.environ.get("ANTIGRAVITY_AGENT") else CLAUDE


# `default` is the ref a bundle's PR merges into, `origin/<branch>`. `spec` is the spec whose
# slice the bundle is, `None` for a plain one; `default` is then its integration branch, or the
# default branch for a one-slice spec, which has none.
Ctx = collections.namedtuple(
    "Ctx",
    "root repo default log_dir bundle_max want tracker backend spec",
    defaults=(CLAUDE, None),
)


def base_name(ctx):
    """The branch a bundle's PR merges into, with no `origin/`."""
    return ctx.default.removeprefix("origin/")


def into_spec(ctx):
    """Whether the bundle's PR merges into a spec's integration branch."""
    return ctx.spec is not None and ctx.default == f"origin/spec-{ctx.spec}"


# What an anchor is: a ticket built by a worker, or a spec parent. As a bundle's kind, `SPEC`
# is the spec's finish, on its integration branch: its slices are `TICKET` bundles.
TICKET, SPEC = "ticket", "spec"
