"""`loop.py tail`: a merged slice's steps in one call, after its merge.
Why each is here: `references/merge-tail.md`.

In order: the outstanding-question gate (`landing.cleanup_ready`), then
`merge-cleanup`, `runfile.land`, the hub check and the frontier. A step that
fails stops the ones after it that depend on it, and says what is left. Run
again over a landing already on record, it repeats only the two reads.
"""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import frontier as frontier_mod
import run_store
import runfile
from clump_repo import fetch, recorded_base, run_clump, slug
from dispatch_view import read_clumps
from holds import LoopError, re_explore
from landing import cleanup_ready
from run_records import checked_sha
from seat_box import git

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import shellcmd
import tracker as issue_tracker
import tracker_core

# The labels a spec run's slices carry (`implement-spec/SKILL.md` § The
# frontier, `references/subagent-slice.md`).
LABELS = ("ready-for-agent", "ready-for-human")


def landed_paths(repo, sha):
    """The paths the squash commit `sha` touched."""
    out = git(["-C", repo, "diff", "--name-only", "--no-renames", f"{sha}^", sha])
    return [p for p in out.splitlines() if p]


def hub_line(repo, sha, candidates):
    said = re_explore(landed_paths(repo, sha), read_clumps(candidates))
    return f"hub       {said or 'none touched'}"


def frontier_lines(repo):
    name = slug(repo)
    said = []
    for label in LABELS:
        try:
            buckets = frontier_mod.frontier(name, label, issue_tracker.GhTracker(name))
        except tracker_core.TrackerError as exc:
            raise LoopError(f"frontier for `{label}`: {exc}") from exc
        said.append(
            frontier_mod.render(buckets)
            or f"frontier  nothing on it for label `{label}`"
        )
    return "\n".join(said)


def merged_into(repo, sha, base):
    """Refuse a sha that is not on `origin/<base>`: a PR's head is a commit
    too, and recording it would read one commit's paths as the landing's."""
    try:
        git(["-C", repo, "merge-base", "--is-ancestor", sha, f"origin/{base}"])
    except LoopError as exc:
        raise LoopError(
            f"{sha} is not on origin/{base}: --sha takes the merge commit, the "
            f"`merged=<sha>` line, never the PR's head ({exc})"
        ) from None


def already_cleaned(repo, entry, branch):
    """Whether a cleanup already removed `branch` and its worktree."""
    try:
        said = shellcmd.git(
            ["-C", repo, "show-ref", "--verify", "--quiet", f"refs/heads/{branch}"],
            ok=(0, 1),
        )
    except shellcmd.CmdError as exc:
        raise LoopError(str(exc)) from None
    return said.returncode == 1 and not Path(entry["workspace"]).exists()


def landed_base(args, entry, repo, branch):
    """The base of a landing whose cleanup already ran, so `branch`'s
    recorded base is gone with it: the merged PR's own, once that PR proves
    `args.sha` is this clump's landing and origin's branch is gone too."""
    pr = entry["pr_up"]
    if not pr:
        raise LoopError(
            f"{branch} and its worktree are gone and the run file has no PR on "
            "record for them: record the landing with `runfile.py land "
            f"{args.run} --clump {args.clump} --sha {args.sha}`"
        )
    command = ["pr", "view", str(pr), "--repo", slug(repo)]
    command += ["--json", "baseRefName,headRefName,state,mergeCommit"]
    try:
        view = json.loads(shellcmd.gh(command, cwd=repo).stdout)
        base, head = view["baseRefName"], view["headRefName"]
        state, merge = view["state"], view["mergeCommit"]
        oid = merge["oid"] if merge else None
    except shellcmd.CmdError as exc:
        raise LoopError(str(exc)) from None
    except (ValueError, KeyError, TypeError) as exc:
        raise LoopError(
            f"gh pr view {pr} did not answer in the expected shape: {exc!r}"
        ) from exc
    if head != branch:
        raise LoopError(f"PR #{pr} is for {head}, not {branch}")
    if state != "MERGED":
        raise LoopError(f"PR #{pr} is not merged (state {state})")
    if not base:
        raise LoopError(f"gh pr view {pr} named no base branch")
    if not oid or not oid.startswith(args.sha):
        raise LoopError(f"PR #{pr} merged at {oid}, not {args.sha}")
    left = git(["-C", repo, "ls-remote", "origin", f"refs/heads/{branch}"])
    if left.strip():
        raise LoopError(
            f"{branch} is still on origin: run `git -C {repo} push origin "
            f"--delete {branch}`, then this line again"
        )
    claim_cleared(args.clump, repo)
    return base


def claim_cleared(ticket, repo):
    """Refuse while `ticket` is still claimed: `merge-cleanup` clears the claim
    after it has removed the branch, so a gone branch does not show it did."""
    name = slug(repo)
    command = ["issue", "view", str(ticket), "--repo", name, "--json", "labels"]
    try:
        view = json.loads(shellcmd.gh(command, cwd=repo).stdout)
        labels = [label["name"] for label in view["labels"]]
    except shellcmd.CmdError as exc:
        raise LoopError(str(exc)) from None
    except (ValueError, KeyError, TypeError) as exc:
        raise LoopError(
            f"gh issue view {ticket} did not answer in the expected shape: {exc!r}"
        ) from exc
    if "in-progress" in labels:
        raise LoopError(
            f"#{ticket} is still claimed: run `gh issue edit {ticket} --repo "
            f"{name} --remove-label in-progress --remove-assignee <login>`, then "
            "this line again"
        )


def clean_and_record(args, entry, repo, root):
    """`merge-cleanup` unless it already ran, then the landing on record."""
    # Everything that can be refused while nothing has been removed yet.
    fetch(repo)
    branch = f"implement-{args.clump}"
    if already_cleaned(repo, entry, branch):
        merged_into(repo, args.sha, landed_base(args, entry, repo, branch))
        print(f"cleanup   already done: {branch} and its worktree are gone")
    else:
        clean(args, entry, repo, branch)
    try:
        runfile.land(args.run, args.clump, args.sha, root)
    except runfile.RunFileError as exc:
        raise LoopError(
            f"the landing was not recorded ({exc}), and the hub and frontier "
            "reads did not run. Cleanup is done: run `runfile.py land "
            f"{args.run} --clump {args.clump} --sha {args.sha}`, then this "
            "line again for the two reads"
        ) from exc


def clean(args, entry, repo, branch):
    """`merge-cleanup`, once `args.sha` reads as on the branch's base."""
    merged_into(repo, args.sha, recorded_base(repo, branch))
    command = ["merge-cleanup", "--repo", repo]
    if entry["kind"] == runfile.SUBAGENT:
        command += ["--unlock-agent", entry["agent"]]
    command.append(branch)
    try:
        cleaned = subprocess.run(command, check=False)
    except OSError as exc:
        raise LoopError(f"merge-cleanup did not run: {exc}") from exc
    if cleaned.returncode != 0:
        raise LoopError(
            f"merge-cleanup exited {cleaned.returncode}: nothing was recorded "
            "and no later step ran. Clear what it names, then run this line again"
        )
    print(f"cleanup   done {branch}", flush=True)


def cmd_tail(args):
    root = runfile.env_root()
    entry, repo = run_clump(args.run, args.clump, root)
    try:
        checked_sha(args.sha)
    except runfile.RunFileError as exc:
        raise LoopError(str(exc)) from exc
    # The gate first: cleanup closes the worker's pane, the only way an owed
    # answer can reach it.
    cleanup_ready(entry, args.outstanding)
    if entry["landed"] == args.sha:
        print("cleanup   already done: the landing is on record")
    elif entry["landed"]:
        raise LoopError(
            f"clump #{args.clump} already landed at {entry['landed']}, not {args.sha}"
        )
    else:
        clean_and_record(args, entry, repo, root)
    print(f"landed    #{args.clump} {args.sha}", flush=True)
    candidates = str(Path(run_store.cache_root(root)) / args.run / "candidates.json")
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
