"""`loop.py tail`: a merged slice's steps in one call, after its merge.
Why each is here: `references/merge-tail.md`.

In order: the outstanding-question gate (`landing.cleanup_ready`), then
`merge-cleanup`, `runfile.land`, the hub check and the frontier. A step that
fails stops the ones after it that depend on it, and says what is left.
"""

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import frontier as frontier_mod
import run_store
import runfile
from dispatch_view import read_clumps
from holds import LoopError, hub_landing, hubs
from landing import cleanup_ready
from run_records import checked_sha, clump_entry
from seat_box import git

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import shellcmd
import tracker as issue_tracker

# A spec run's slices carry it (`implement-spec/SKILL.md` § The frontier).
LABEL = "ready-for-agent"


def run_clump(run_id, lowest, root=None):
    """`(run, entry, repo)` for one clump of one run."""
    try:
        run = runfile.load(run_id, root)
        return run, clump_entry(run, lowest), runfile.target_repo(run)
    except runfile.RunFileError as exc:
        raise LoopError(str(exc)) from exc


def fetch(repo):
    git(["-C", repo, "fetch", "--quiet", "origin"], timeout=120)


def slug(repo):
    """`owner/name` of `repo`'s origin."""
    try:
        name = shellcmd.origin_slug(repo)
    except shellcmd.CmdError as exc:
        raise LoopError(str(exc)) from None
    if name is None:
        raise LoopError(f"origin of {repo} is not a github.com remote")
    return name


def landed_paths(repo, sha):
    """The paths the squash commit `sha` touched."""
    out = git(["-C", repo, "diff", "--name-only", "--no-renames", f"{sha}^", sha])
    return [p for p in out.splitlines() if p]


def hub_line(repo, sha, candidates):
    hub_files = hubs(read_clumps(candidates))
    landed = landed_paths(repo, sha)
    if hub_landing(landed, hub_files):
        return "hub       re-explore: this landing touched " + ", ".join(
            sorted(set(landed) & hub_files)
        )
    return "hub       none touched"


def frontier_lines(repo):
    name = slug(repo)
    try:
        said = frontier_mod.render(
            frontier_mod.frontier(name, LABEL, issue_tracker.GhTracker(name))
        )
    except issue_tracker.TrackerError as exc:
        raise LoopError(f"frontier: {exc}") from exc
    return said or f"frontier  nothing on it for label `{LABEL}`"


def cmd_tail(args):
    root = runfile.env_root()
    _, entry, repo = run_clump(args.run, args.clump, root)
    try:
        checked_sha(args.sha)
    except runfile.RunFileError as exc:
        raise LoopError(str(exc)) from exc
    # The gate first: cleanup closes the worker's pane, the only way an owed
    # answer can reach it.
    cleanup_ready(entry, args.outstanding)
    # Then everything that can be refused while nothing has been removed yet.
    fetch(repo)
    git(["-C", repo, "cat-file", "-e", f"{args.sha}^{{commit}}"])
    command = ["merge-cleanup", "--repo", repo]
    if entry["kind"] == runfile.SUBAGENT:
        command += ["--unlock-agent", entry["agent"]]
    command.append(f"implement-{args.clump}")
    try:
        cleaned = subprocess.run(command, check=False)
    except OSError as exc:
        raise LoopError(f"merge-cleanup did not run: {exc}") from exc
    if cleaned.returncode != 0:
        raise LoopError(
            f"merge-cleanup exited {cleaned.returncode}: nothing was recorded "
            "and no later step ran. Clear what it names, then run this line again"
        )
    print(f"cleanup   done implement-{args.clump}", flush=True)
    try:
        runfile.land(args.run, args.clump, args.sha, root)
    except runfile.RunFileError as exc:
        raise LoopError(
            f"the landing was not recorded ({exc}); cleanup is done, so record "
            f"it with `runfile.py land {args.run} --clump {args.clump} --sha {args.sha}`"
        ) from exc
    print(f"landed    #{args.clump} {args.sha}", flush=True)
    candidates = str(
        Path(run_store.cache_root(root)) / args.run / "candidates.json"
    )
    # Each of the two reads is reported on its own: one that cannot answer must
    # not hide the other, nor read as "nothing there".
    failed = []
    for name, read in (
        ("hub", lambda: hub_line(repo, args.sha, candidates)),
        ("frontier", lambda: frontier_lines(repo)),
    ):
        try:
            print(read(), flush=True)
        except LoopError as exc:
            failed.append(name)
            print(f"{name:<9} unknown: {exc}", flush=True)
    return 1 if failed else 0
