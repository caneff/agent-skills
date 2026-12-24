#!/usr/bin/env python3
"""The merge check: did the worker dispose of every review finding?

    python3 implement/fix_check.py <ticket> [<branch, default implement-<ticket>>]

Run from any checkout. The controller passes `origin/implement-<ticket>`, the
head the PR merges. It verifies:

- `dispositions-<n>.jsonl` exists (empty when every reviewer found nothing: a
  missing file is not a clean review), every finding id in
  `findings-{standards,spec,correctness}-<n>.jsonl` has exactly one line in
  it, and every line names a finding;
- a `fixed` line's sha is a hex commit on the branch, past `origin`'s default
  branch;
- a `moved` line's ticket is open and is not the ticket under review (the
  merge would close it and lose the finding); a ticket this PR closes is
  accepted;
- a `disputed` line gives a reason;
- a correctness finding's line carries `rating`, CONFIRMED or PLAUSIBLE;
- every review that ran left a sidecar beside its completion marker
  `findings-<axis>-<n>.done`: an empty file is also what a crashed reviewer
  leaves (defect class 1);
- every file of the review is newer than the branch's first authored commit,
  so a leftover of an earlier dispatch is not read as this one;
- every sidecar has a `review_ledger.py append --type <axis>` row whose
  `sidecar_sha256` matches the file on disk; a row from an earlier dispatch is
  refused with the line to re-run. A skip row (`--skip-reason`) needs no
  sidecar and excuses round 1 only.

Each later round is read the same way: `findings-<axis>-<n>-rK.jsonl`, its
`-rK.done` marker and a row of `round: K`. A marker with no sidecar is refused,
as is a sidecar with no marker.

A slice of a spec run runs no review wave. The check reads that from
`git config branch.implement-<ticket>.base` naming `spec-<p>`, never from a
missing dispositions file (defect class 1), and then looks for no review file.
`origin/spec-<p>` must exist but need not be an ancestor of the branch, since
another slice landing moves it past a slice already built. An open PR from `implement-<ticket>` must
target `spec-<p>`: a slice PR into the default branch would land unreviewed.
No open PR yet passes and says so.

A spec's own review is keyed on the spec number: `<ticket>` is the spec and the
branch is `spec-<ticket>`. A finding `moved` onto a slice the integration PR
closes passes while the slice is open; onto the spec itself it is refused.

Exit 0 and one line when every finding is disposed; 1 and one line per
problem; 2 on usage or an environment that cannot answer (git, `gh`, an
unreadable file).
"""

import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "multi-axis-code-review"))
sys.path.insert(0, str(HERE.parent / "implement-spec"))
import review_cache
import runfile
from fix_check_findings import Unanswerable, findings

sys.path.insert(0, str(HERE.parent / "common"))
import shellcmd
import tracker as issue_tracker
import tracker_core

# The same shape flow/lane merge_cleanup/merged.rs `recorded_spec_base` accepts;
# a change to one is a change to both.
SPEC_BASE = re.compile(r"spec-\d+\Z")
SHA = re.compile(r"[0-9a-f]{7,40}\Z")


def git(*args, ok=(0,)):
    """git's stdout; None when it exits with a status in `ok` other than 0 (git's own "not there"
    code for the call, `config --get`'s 1). Any exit outside `ok` is Unanswerable."""
    try:
        done = shellcmd.git(list(args), ok=ok)
    except shellcmd.CmdError as e:
        raise Unanswerable(f"`git {' '.join(args)}` failed: {e}") from None
    return done.stdout.strip() if done.returncode == 0 else None


def slice_base(n):
    """`spec-<p>` when dispatch recorded ticket `n` as a slice of spec <p>, else None."""
    base = git("config", "--get", f"branch.implement-{n}.base", ok=(0, 1))
    return base if base and SPEC_BASE.match(base) else None


def tracker():
    try:
        slug = shellcmd.origin_slug(".")
    except shellcmd.CmdError as e:
        raise Unanswerable(f"origin could not be read: {e}") from None
    if slug is None:
        raise Unanswerable(
            "origin is not a github.com remote, so GitHub cannot be asked"
        )
    return issue_tracker.GhTracker(slug)


def slice_prs(n):
    """`(number, base)` of each open PR from `implement-<n>`, as GitHub holds it."""
    try:
        prs = tracker().open_prs(f"implement-{n}")
    except tracker_core.TrackerError as e:
        raise Unanswerable(f"`gh pr list --head implement-{n}` failed: {e}") from None
    return [(str(pr["number"]), pr["baseRefName"]) for pr in prs]


def reviews_dir():
    """The review cache directory of this repo, chosen by `review_cache.cache_dir_for`, the one rule for it."""
    try:
        return str(review_cache.cache_dir_for(Path.cwd()))
    except review_cache.CacheDirError as exc:
        raise Unanswerable(str(exc)) from exc


class Branch:
    """The branch under review: its commits past the default branch, and their
    start time. The start is the earliest author time, not committer time: a rebase
    after the review wave rewrites every committer date to now, which would read
    each sidecar as older than the branch. A redispatch reusing commits authored
    before its predecessor's sidecars cannot tell them from its own."""

    def __init__(self, name):
        self.name = name
        try:
            self.base = shellcmd.default_branch(".")
        except shellcmd.CmdError as e:
            raise Unanswerable(str(e)) from None
        self.commits = set(git("rev-list", f"{self.base}..{name}").split())
        stamps = [
            int(t) for t in git("log", f"{self.base}..{name}", "--format=%at").split()
        ]
        self.started = min(stamps) if stamps else None

    def fresh(self, path):
        if self.started is None or Path(path).stat().st_mtime >= self.started:
            return None
        return (
            f"{Path(path).name} is older than the first commit of {self.name} — a leftover of "
            "an earlier dispatch of this ticket, not this review"
        )


def moved_state(ticket):
    """`OPEN` or `CLOSED`, as GitHub holds ticket `ticket`; a ticket gh cannot read is Unanswerable."""
    try:
        return str(tracker().issue(ticket).get("state", "")).upper()
    except tracker_core.TrackerError as e:
        raise Unanswerable(f"`gh issue view {ticket}` failed: {e}") from None


def check_disposition(obj, n, branch):
    fid, outcome = obj["id"], obj["outcome"]
    if outcome == "disputed" and not str(obj.get("reason", "")).strip():
        return f"{fid}: disputed without a reason"
    if outcome == "fixed":
        sha = str(obj.get("sha", ""))
        resolved = None
        if SHA.match(sha):
            resolved = git(
                "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}", ok=(0, 1)
            )
        if resolved not in branch.commits:
            return (
                f"{fid}: fixed sha {sha or '(none)'} is not a hex commit on {branch.name} past "
                f"{branch.base}"
            )
    if outcome == "moved":
        ticket = obj.get("ticket")
        if not isinstance(ticket, int) or isinstance(ticket, bool):
            return f"{fid}: moved without a ticket number"
        if ticket == n:
            return f"{fid}: moved ticket #{ticket} is the ticket this review is of, so the merge would close it"
        state = moved_state(ticket)
        if state != "OPEN":
            return f"{fid}: moved ticket #{ticket} is {state}, not OPEN"
    return None


def check(n, branch_name):
    if spec := slice_base(n):
        git("rev-parse", "--verify", f"{branch_name}^{{commit}}")
        if (
            git(
                "rev-parse",
                "--verify",
                "--quiet",
                f"refs/remotes/origin/{spec}",
                ok=(0, 1),
            )
            is None
        ):
            return [
                f"branch.implement-{n}.base names {spec}, but origin/{spec} does not exist — a key "
                "left from an ended spec or set by hand is no slice; fetch, or remove the key"
            ], ""
        summary = (
            f"{branch_name} is a slice of {spec}, no review wave: the spec is reviewed once on "
            f"{spec} (branch.implement-{n}.base)"
        )
        prs = slice_prs(n)
        wrong = [
            f"PR #{number} from implement-{n} targets {base}, not {spec}: it would land there "
            f"unreviewed — gh pr edit {number} --base {spec}"
            for number, base in prs
            if base != spec
        ]
        if wrong:
            return wrong, ""
        if not prs:
            return (
                [],
                f"{summary}; no open PR from implement-{n} yet, its base is checked at the merge",
            )
        return [], f"{summary}; " + ", ".join(
            f"PR #{number} into {base}" for number, base in prs
        )
    reviews = reviews_dir()
    branch = Branch(branch_name)
    ids, problems = findings(reviews, n, branch.fresh)
    sidecar = review_cache.dispositions_path(reviews, n)
    lines = []
    if not Path(sidecar).exists():
        problems.append(
            f"{Path(sidecar).name} is missing — the worker writes it, "
            "empty when every reviewer found nothing"
        )
    else:
        if fresh := branch.fresh(sidecar):
            problems.append(fresh)
        try:
            lines = runfile.read_dispositions(sidecar)
        except runfile.RunFileError as exc:
            problems.append(str(exc))
            return problems, ""
    disposed = {obj["id"] for _, obj in lines}
    for _, obj in lines:
        if obj["id"] not in ids:
            problems.append(f"{obj['id']} is no finding of this ticket's review")
        elif problem := check_disposition(obj, n, branch):
            problems.append(problem)
    problems.extend(
        f"no disposition for {fid}" for fid in dict.fromkeys(ids) if fid not in disposed
    )
    return problems, f"{len(set(ids))} findings, each disposed once"


def main(argv):
    if not argv or not argv[0].isdigit() or len(argv) > 2:
        print(
            "usage: fix-check.sh <ticket number> [<branch, default implement-<ticket>>]",
            file=sys.stderr,
        )
        return 2
    n = int(argv[0])
    try:
        problems, summary = check(n, argv[1] if len(argv) > 1 else f"implement-{n}")
    except Unanswerable as exc:
        print(f"fix check: {exc}", file=sys.stderr)
        return 2
    if problems:
        print("\n".join(f"fix check: {p}" for p in problems))
        return 1
    print(f"fix check: {summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
