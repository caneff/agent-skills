#!/usr/bin/env python3
"""`pr_tail.py --title <title> --ticket <n> [--ticket <m>...]`: a worker's PR
steps in one call, after it has written the body file
(`implement/references/pr.md` § The PR).

In order: `stale_refs.py`, `pre-report-gate.sh` on HEAD, `git push`, the PR
(created from the body file, or its body rewritten when already open), the
`selector:` comment `revalidate.py` left for HEAD, `pr_settle.py`, the
closing-issue check and `merge-cleanup --dry-run`. One verdict line per step; a
failed step stops the ones after it, which are listed as not run.

`--draft` runs only the first half, the PR opened as a draft, so CI starts while the
seam runs (`implement/references/review.md` § Review step 3): preflight, `ci`, stale,
gate, push, pr. It settles nothing, posts nothing and records no "PR up". The same
call without `--draft`, once the seam is green, rewrites the body, marks the draft
ready and goes on as above. A repo whose workflows never run on a pull request opens
no draft: exit 4, and the call is made once, after the seam, as before.

A branch recording `branch.<name>.base` is a slice: it diffs against and opens
into `origin/spec-<p>`, and has no closing-issue check.

A repo that is not the user's is refused here, as is the default branch: the
push and the create run where the git guard cannot read them. Exit 0 every step
passed; 1 a step failed; 4 `--draft` opened nothing (no PR checks); 3 checks
still running at `--checks-seconds`, none failed (run it again); 2 a usage error.
"""

import argparse
import json
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "common"))
sys.path.insert(0, str(HERE.parent / "multi-axis-code-review"))
sys.path.insert(0, str(HERE.parent / "implement-spec"))
import pr_checks
import pr_door
import pr_settle
import review_cache
import runfile
import seam_listing
import shellcmd
import tracker as issue_tracker
import tracker_core
from clump_repo import recorded_base
from frontier import visible
from holds import LoopError

CLOSE_READS = 3
NO_DRAFT_EXIT = 4
ONE_WAY_DOOR = re.compile(r"\s*one-way\s*:.*")
# A line of capitals alone: a placeholder (`SEAMLINE`) left where the test results go.
PLACEHOLDER_LINE = re.compile(r"\s*[A-Z]{5,}\s*")


class NoDraft(Exception):
    """`--draft` on a repo with no PR checks: nothing to start early, nothing opened."""


class StepError(Exception):
    def __init__(self, message, status=1):
        super().__init__(message)
        self.status = status


def script(args):
    """`(status, stdout, stderr)` of a tool that bounds its own wait; one that
    did not start raises, never a status a caller could read as a pass."""
    done = shellcmd.run(args, ok=None, timeout=None)
    return done.returncode, done.stdout.strip(), done.stderr.strip()


def say(step, verdict):
    print(f"{step:<8}  {verdict}", flush=True)


def details(*texts):
    for text in texts:
        for line in text.splitlines():
            print(f"          {line}", flush=True)


class Tail:
    def __init__(self, args):
        self.args = args
        self.branch = shellcmd.git(["branch", "--show-current"]).stdout.strip()
        self.default = shellcmd.default_branch(".").removeprefix("origin/")
        # '' unless dispatch recorded an integration branch: a slice.
        base = recorded_base(".", self.branch) if self.branch else self.default
        self.base = "" if base == self.default else base
        self.slug = shellcmd.origin_slug(".")
        self.body = args.body_file or str(
            review_cache.cache_dir_for(".") / f"pr-body-{min(args.ticket)}.md"
        )
        self.wt = Path(
            shellcmd.git(["rev-parse", "--show-toplevel"]).stdout.strip()
        ).resolve()
        common = shellcmd.git(
            ["rev-parse", "--path-format=absolute", "--git-common-dir"]
        ).stdout.strip()
        self.primary = Path(common).parent.resolve()
        self.pr = None

    def preflight(self):
        if self.branch in ("", self.default, self.base):
            raise StepError(
                f"refusing: `{self.branch or 'detached HEAD'}` is no work branch"
            )
        if not self.slug:
            raise StepError("refusing: origin is not a github.com repo")
        # `git push` goes to the push URL, which may name another repo.
        pushes = shellcmd.git(["remote", "get-url", "--push", "--all", "origin"])
        for url in pushes.stdout.split():
            if (shellcmd.url_slug(url) or "").lower() != self.slug.lower():
                raise StepError(f"refusing: origin pushes to {url}, not {self.slug}")
        try:
            pr_settle.require_own_repo(self.slug)
        except pr_settle.SettleError as exc:
            raise StepError(f"refusing to push or open a PR: {exc}") from exc
        try:
            body = Path(self.body).read_text(encoding="utf-8")
        except OSError as exc:
            raise StepError(f"no PR body file: {exc}") from exc
        for n in self.args.ticket:
            if not re.search(rf"^Closes #{n}[ \t]*\r?$", body, re.M):
                raise StepError(f"{self.body} has no bare `Closes #{n}` line")
        check_door(body, self.body)
        check_placeholders(body, self.body)
        say("preflight", "pass")

    def ci(self):
        """A draft only pays where CI runs on the PR; a lookup that cannot answer counts
        as CI (`pr_checks.runs_on_pull_request`)."""
        if not pr_checks.runs_on_pull_request(issue_tracker.GhTracker(self.slug)):
            raise NoDraft("no workflow runs on a pull request")
        say("ci", "pass: the repo runs checks on its PRs")

    def stale(self):
        command = [sys.executable, str(HERE / "stale_refs.py")]
        if self.base:
            command += ["--base", f"origin/{self.base}"]
        status, out, err = script(command)
        if status == 0:
            say("stale", "pass: no stale reference")
        elif status == 1 and out and self.args.stale_ok:
            say("stale", "pass: --stale-ok, name each hit under Decisions made")
            details(out)
        else:
            details(out, err)
            raise StepError(
                "stale references: fix each, or name it under Decisions made and "
                "pass --stale-ok"
                if status == 1
                else f"stale_refs.py exited {status}"
            )

    def gate(self):
        sha = shellcmd.git(["rev-parse", "HEAD"]).stdout.strip()
        status, out, err = script(["bash", str(HERE / "pre-report-gate.sh"), sha])
        if status != 0:
            details(out)
            raise StepError(err or f"pre-report-gate.sh exited {status}")
        say("gate", f"pass: {out}")

    def push(self):
        status, out, err = script(["git", "push", "-u", "origin", self.branch])
        if status != 0:
            details(out)
            raise StepError(f"git push exited {status}: {err}")
        say("push", f"pass: {self.branch}")

    def open_pr(self):
        found = issue_tracker.GhTracker(self.slug).open_prs(self.branch)
        if found:
            into, wanted = found[0]["baseRefName"], self.base or self.default
            if into != wanted:
                raise StepError(
                    f"{found[0]['url']} is already open into {into}, not {wanted}: "
                    f"`gh pr edit {found[0]['number']} --base {wanted}`"
                )
            self.pr = str(found[0]["number"])
            url = found[0]["url"]
            view = issue_tracker.GhTracker(self.slug).pr_view(self.pr, "isDraft")
            is_draft = (
                view.get("isDraft") is not False
            )  # an unsure read counts as a draft
            if self.args.draft and not is_draft:
                say("pr", f"pass: {url} (already ready, left as it is)")
                return
            shellcmd.gh(
                ["pr", "edit", self.pr, "--repo", self.slug, "--body-file", self.body]
            )
            if self.args.draft or not is_draft:
                say("pr", f"pass: {url} (already open, body rewritten)")
                return
            self.require_seam_line()
            shellcmd.gh(["pr", "ready", self.pr, "--repo", self.slug])
            say("pr", f"pass: {url} (body rewritten, marked ready)")
            return
        command = ["pr", "create", "--repo", self.slug, "--head", self.branch]
        command += ["--title", self.args.title, "--body-file", self.body]
        if self.args.draft:
            command += ["--draft"]
        if self.base:
            command += ["--base", self.base]
        url = shellcmd.gh(command).stdout.strip().splitlines()[-1:]
        found = re.search(r"/pull/(\d+)$", url[0]) if url else None
        if not found:
            raise StepError(f"gh pr create printed no PR URL: {url}")
        self.pr = found[1]
        say("pr", f"pass: {url[0]}")

    def require_seam_line(self):
        """A draft turns ready only on a body that names the seam's verdict at HEAD, so a
        red or missing seam leaves it a draft (#3329)."""
        head = shellcmd.git(["rev-parse", "HEAD"]).stdout.strip()
        body = Path(self.body).read_text(encoding="utf-8")
        if not re.search(rf"^Seam (run|deferred) at: {head}\b", body, re.M):
            raise StepError(
                f"{self.body} has no `Seam run at: {head}` line: the draft stays a draft "
                "until the seam has passed at HEAD"
            )

    def listing(self):
        """What the nightly backstop reads. It gates nothing, so a
        failed post is said, and the file is kept for the next call."""
        if self.base:
            say("listing", "n/a: the backstop reads no slice PR")
            return
        sha = shellcmd.git(["rev-parse", "HEAD"]).stdout.strip()
        kept = seam_listing.listing_file(sha)
        posted = seam_listing.listing_file(f"{sha}.posted")
        if not kept.is_file():
            if posted.is_file():
                say("listing", f"pass: already posted for {sha}")
            else:
                say("listing", f"none at {sha}: no green narrowed run left one to post")
            return
        why = seam_listing.post(self.pr, self.slug, kept.read_text(encoding="utf-8"))
        if why:
            say("listing", f"not posted, run this again: {why}")
            return
        kept.replace(posted)
        say("listing", "pass: posted what the seam run selected")

    def settle(self):
        command = [sys.executable, str(HERE / "pr_settle.py"), self.pr]
        command += ["--repo", self.slug]
        if self.args.checks_seconds:
            command += ["--checks-seconds", str(self.args.checks_seconds)]
        status, out, err = script(command)
        if status != 0:
            details(out, err)
            raise StepError(
                "checks still running: run this again"
                if status == pr_settle.PENDING_EXIT
                else f"pr_settle.py exited {status}",
                status if status == pr_settle.PENDING_EXIT else 1,
            )
        say("settle", f"pass: {out}")

    def closes(self):
        if self.base:
            say("closes", f"n/a: a slice PR into {self.base}")
            return
        tracker = issue_tracker.GhTracker(self.slug)
        for attempt in range(CLOSE_READS):
            if attempt:
                time.sleep(pr_settle.POLL_SECONDS)
            listed = tracker.pr_view(self.pr, "closingIssuesReferences")
            closing = closing_numbers(listed, self.slug)
            missing = [n for n in self.args.ticket if n not in closing]
            if not missing:
                say("closes", f"pass: {', '.join(f'#{n}' for n in sorted(closing))}")
                return
        raise StepError(
            f"closingIssuesReferences lacks {', '.join(f'#{n}' for n in missing)}: "
            "fix the body file and run this again; still missing then, tell the controller"
        )

    def cleanup(self):
        status, out, err = script(
            ["merge-cleanup", "--repo", str(self.primary), self.branch, "--dry-run"]
        )
        blockers = [
            ln
            for ln in (out + "\n" + err).splitlines()
            if ln.startswith(("blocker: ", "blockers: "))
        ]
        if not blockers:
            # Not "none": a dry run that stopped early never looked.
            details(out, err)
            raise StepError(
                f"merge-cleanup --dry-run (exit {status}) printed no blocker line, "
                "so what blocks the cleanup is unknown: say so in the report"
            )
        say("cleanup", "pass: copy these into `Cleanup blockers`")
        details("\n".join(blockers))

    def record_pr_up(self):
        """Record `pr_up` on every active unsettled clump for this worktree or
        branch, so cleanup never has to read the PR number out of the worker's
        prose in the Stop hook."""
        pr_num = int(self.pr)
        root = runfile.env_root()
        recorded = []
        for _, run, error in runfile.run_files(root):
            if error is not None:
                raise error
            repo_raw = run.get("repo")
            repo_resolved = Path(repo_raw).resolve() if repo_raw else None
            for clump in run["clumps"]:
                if runfile.settled(clump):
                    continue
                ws_match = Path(clump["workspace"]).resolve() == self.wt
                branch_match = (
                    repo_resolved == self.primary
                    and self.branch == f"implement-{clump['tickets'][0]}"
                )
                if ws_match or branch_match:
                    if clump.get("pr_up") != pr_num:
                        runfile.pr_up(run["run_id"], clump["tickets"][0], pr_num, root)
                    recorded.append(f"{run['run_id']} #{clump['tickets'][0]}")
        if recorded:
            say("pr-up", f"pass: PR #{pr_num} in {', '.join(recorded)}")
        else:
            say("pr-up", "pass: no active unsettled clump")


def check_door(body, body_path):
    """Require at least one bare `Door: two-way` or `Door: one-way:` line
    (matching `pr_door.door_refusal`'s grammar) and reject any invalid or
    conflicting `Door:` lines."""
    values = pr_door.door_values(body)
    if not values:
        raise StepError(
            f"{body_path} has no bare `Door: two-way` or `Door: one-way:` line"
        )
    bad = [
        v
        for v in values
        if not pr_door.TWO_WAY.fullmatch(v) and not ONE_WAY_DOOR.fullmatch(v)
    ]
    if bad:
        raise StepError(
            f"{body_path} has invalid `Door:{bad[0].rstrip()}` "
            "(expected `Door: two-way` or `Door: one-way:`)"
        )
    if any(pr_door.TWO_WAY.fullmatch(v) for v in values) and any(
        ONE_WAY_DOOR.fullmatch(v) for v in values
    ):
        raise StepError(f"{body_path} has conflicting `Door:` lines")


def check_placeholders(body, body_path):
    """Refuse a body with a visible line of five or more capitals and nothing else, naming
    it. A line in a fence, quote or indented block is code or quotation, never a placeholder."""
    for _, line in visible(body.splitlines()):
        if PLACEHOLDER_LINE.fullmatch(line):
            raise StepError(
                f"{body_path} has a leftover placeholder line `{line.strip()}`: "
                "write its content or delete it"
            )


def closing_numbers(listed, slug):
    refs = listed.get("closingIssuesReferences")
    if not isinstance(refs, list):
        raise StepError("gh pr view returned no closingIssuesReferences")
    numbers = set()
    for ref in refs:
        repo = ref.get("repository") or {}
        owner = (repo.get("owner") or {}).get("login", "")
        if f"{owner}/{repo.get('name', '')}".lower() == slug.lower():
            numbers.add(ref.get("number"))
    return numbers


DRAFT_STEPS = ("preflight", "ci", "stale", "gate", "push", "pr")
STEPS = (
    "preflight",
    "stale",
    "gate",
    "push",
    "pr",
    "listing",
    "settle",
    "closes",
    "cleanup",
    "pr-up",
)


def run_tail(args):
    steps = DRAFT_STEPS if args.draft else STEPS
    step, tail = steps[0], None
    try:
        for step in steps:
            if tail is None:
                tail = Tail(args)
                tail.preflight()
            else:
                method = (
                    "open_pr"
                    if step == "pr"
                    else "record_pr_up"
                    if step == "pr-up"
                    else step
                )
                getattr(tail, method)()
    except NoDraft as exc:
        say(step, f"n/a: {exc}; no draft opened, make this call once after the seam")
        return NO_DRAFT_EXIT
    except (
        StepError,
        LoopError,
        runfile.RunFileError,
        shellcmd.CmdError,
        tracker_core.TrackerError,
        review_cache.CacheDirError,
        json.JSONDecodeError,
    ) as exc:
        say(step, f"FAIL: {exc}")
        left = steps[steps.index(step) + 1 :]
        if left:
            print(f"not run: {', '.join(left)}")
        return getattr(exc, "status", 1)
    return 0


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--title", required=True)
    ap.add_argument("--ticket", type=int, action="append", required=True)
    ap.add_argument("--body-file", help="default: the review cache's pr-body-<n>.md")
    ap.add_argument(
        "--stale-ok",
        action="store_true",
        help="go on past stale_refs hits, each named under Decisions made",
    )
    ap.add_argument(
        "--draft",
        action="store_true",
        help="open the PR as a draft and stop, so CI runs beside the seam",
    )
    ap.add_argument("--checks-seconds", type=pr_settle.positive_seconds)
    return run_tail(ap.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
