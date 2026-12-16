"""`loop.py pr-check`: the controller's mechanical checks on a "PR up", one
verdict line each. The rules are `implement/references/merge.md` § The merge
step 2 and `implement/references/merge-seam.md`; this only runs them.

    pr         pass | fail | unknown   not draft, CLEAN, checks in, on the right base
    gate       pass | fail | unknown   pre-report-gate.sh in the worker's workspace
    fix-check  pass | fail | unknown   fix-check.sh on origin/implement-<n>
    ancestry   yes | no | unknown      origin/<base> is already in the PR's head
    seam       ci | skip | rerun | unknown   what the merge owes the seam

`unknown` is a check that could not run, never a pass. The last two lines
judge nothing: they say which path the merge takes. Exit 0 all passed, 1 a
check failed (the worker's to fix), 2 something could not be read.
"""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import runfile
from clump_repo import fetch, recorded_base, run_clump, slug
from holds import LoopError
from seat_box import INTEGRATION_BRANCH

IMPLEMENT = Path(__file__).resolve().parent.parent / "implement"
# A "PR up" follows the worker's own CLEAN read, and a controller inside a tool
# call hears no worker, so running checks are waited on only this long.
SETTLE_CHECKS_SECONDS = 60


def run(command, cwd):
    """`(exit status, stdout, stderr)`; a command that did not run is status
    None, so no caller reads it as a refusal or a pass."""
    try:
        done = subprocess.run(
            command, cwd=cwd, capture_output=True, text=True, check=False
        )
    except OSError as exc:
        return None, "", str(exc)
    return done.returncode, done.stdout.strip(), done.stderr.strip()


def one_line(text):
    """The text's lines joined into one."""
    return " | ".join(ln.strip() for ln in text.splitlines() if ln.strip())


def verdict(status, out, err):
    """pass on 0, fail on 1, else unknown: the scripts' own contract."""
    word = {0: "pass", 1: "fail"}.get(status, "unknown")
    return word, one_line(out if status == 0 else err or out) or f"exit {status}"


def read_view(pr, name, repo):
    status, out, err = run(
        [
            "gh",
            "pr",
            "view",
            str(pr),
            "--repo",
            name,
            "--json",
            "headRefOid,baseRefName,statusCheckRollup",
        ],
        repo,
    )
    if status != 0:
        raise LoopError(f"gh pr view {pr} failed: {one_line(err) or status}")
    try:
        view = json.loads(out)
        head, base = view["headRefOid"], view["baseRefName"]
        checks = view["statusCheckRollup"]
    except (ValueError, KeyError, TypeError) as exc:
        raise LoopError(f"gh pr view {pr} answered without {exc}") from exc
    if not head or not base or not isinstance(checks, list):
        raise LoopError(f"gh pr view {pr} answered with an empty field")
    return head, base, checks


def pr_line(pr, name, repo, base, seen_base):
    status, out, err = run(
        [
            sys.executable,
            str(IMPLEMENT / "pr_settle.py"),
            str(pr),
            "--repo",
            name,
            "--checks-seconds",
            str(SETTLE_CHECKS_SECONDS),
        ],
        repo,
    )
    if status == 0 and seen_base != base:
        return "fail", (
            f"base is {seen_base}, expected {base}: the worker runs "
            f"`gh pr edit {pr} --repo {name} --base {base}`"
        )
    if status == 3:
        return "unknown", f"checks still running: run this again. {one_line(out)}"
    word, detail = verdict(status, out, err)
    return word, detail if word == "pass" else one_line(f"{out}\n{err}") or detail


def ancestry(repo, base, head):
    status, _, err = run(
        ["git", "-C", repo, "merge-base", "--is-ancestor", f"origin/{base}", head], repo
    )
    if status == 0:
        return "yes", f"origin/{base} is in {head[:12]}"
    if status == 1:
        return "no", f"origin/{base} has moved past {head[:12]}"
    return "unknown", one_line(err) or f"exit {status}"


def seam_line(repo, base, head, checks, seam_run_at, in_head):
    selector = [sys.executable, str(IMPLEMENT / "selector_check.py")]
    status, _, err = run(
        [*selector, "ci", "--root", ".", "--rev", f"origin/{base}"], repo
    )
    if status == 0 and checks:
        return "ci", "CI runs the seam: merge on green, no rerun"
    if status not in (0, 1):
        return "unknown", one_line(err) or f"selector_check.py ci exit {status}"
    if seam_run_at != head:
        ran = seam_run_at or "none given (--seam-run-at)"
        return "rerun", f"the worker's `Seam run at:` is {ran}, not the head"
    if in_head != "yes":
        return "rerun", f"the base is not in the head ({in_head})"
    compare = ["seam-section", "--root", ".", "--base-rev", f"origin/{base}"]
    status, out, err = run([*selector, *compare, "--head-rev", head], repo)
    if status == 0:
        return "skip", "the base is in the head and the worker's run is at the head"
    return "rerun", one_line(err or out) or f"seam-section exit {status}"


def cmd_pr_check(args):
    try:
        return check(args)
    except LoopError as exc:
        print(f"loop.py: pr-check could not read: {exc}", file=sys.stderr)
        return 2


def check(args):
    entry, repo = run_clump(args.run, args.clump, runfile.env_root())
    fetch(repo)
    name = slug(repo)
    branch = f"implement-{args.clump}"
    base = recorded_base(repo, branch)
    head, seen_base, checks = read_view(args.pr, name, repo)
    # A slice whose base went unrecorded must not be told to retarget at the
    # default branch.
    if INTEGRATION_BRANCH.fullmatch(seen_base) and not INTEGRATION_BRANCH.fullmatch(
        base
    ):
        raise LoopError(
            f"PR {args.pr} targets {seen_base} and branch.{branch}.base is not "
            "recorded, so which base is right cannot be told"
        )
    in_head = ancestry(repo, base, head)
    workspace = entry["workspace"]
    if Path(workspace).is_dir():
        gate = verdict(
            *run(["bash", str(IMPLEMENT / "pre-report-gate.sh"), head], workspace)
        )
    else:
        gate = ("unknown", f"no workspace at {workspace}")
    checked = [
        ("pr", pr_line(args.pr, name, repo, base, seen_base)),
        ("gate", gate),
        (
            "fix-check",
            verdict(
                *run(
                    [
                        "bash",
                        str(IMPLEMENT / "fix-check.sh"),
                        str(args.clump),
                        f"origin/{branch}",
                    ],
                    repo,
                )
            ),
        ),
    ]
    paths = [
        ("ancestry", in_head),
        (
            "seam",
            seam_line(repo, base, head, checks, args.seam_run_at, in_head[0]),
        ),
    ]
    print(f"head      {head}")
    for label, (word, detail) in checked + paths:
        print(f"{label:<9} {word:<7} {detail}")
    words = [word for _, (word, _) in checked]
    if "fail" in words:
        return 1
    return 2 if "unknown" in words + [w for _, (w, _) in paths] else 0
