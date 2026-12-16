#!/usr/bin/env python3
"""`pr_tail.py --title <title> --ticket <n> [--ticket <m>...]`: a worker's PR
steps in one call (#2866), after it has written the body file
(`implement/references/pr.md` § The PR).

In order: `stale_refs.py`, `pre-report-gate.sh` on HEAD, `git push`, the PR
(created from the body file, or its body rewritten when it is already open),
`pr_settle.py`, the closing-issue check and `merge-cleanup --dry-run`. One
verdict line per step; a step that fails stops the ones after it, which are
listed as not run. Run again after a fix, it reuses the open PR.

A branch recording `branch.<name>.base` is a slice: it diffs against and opens
into `origin/spec-<p>`, and has no closing-issue check.

The push and the create run inside this process, where the git guard cannot
read them, so a repo that is not the user's is refused here, as is the default
branch. Exit 0 every step passed; 1 a step failed; 3 checks still running at
`--checks-seconds`, none failed (run it again); 2 a usage error.
"""

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "common"))
sys.path.insert(0, str(HERE.parent / "multi-axis-code-review"))
import pr_settle
import review_cache
import shellcmd
import tracker as issue_tracker

STEPS = ("stale", "gate", "push", "pr", "settle", "closes", "cleanup")
CLOSE_READS = 3
CLOSE_WAIT = 5.0


class StepError(Exception):
    def __init__(self, message, status=1):
        super().__init__(message)
        self.status = status


def script(args):
    """`(status, stdout, stderr)` of a tool; one that did not start is a
    failed step, never a status a caller could read as a pass."""
    try:
        done = subprocess.run(
            args, capture_output=True, text=True, env=shellcmd.scrubbed_env()
        )
    except OSError as exc:
        raise StepError(f"{args[0]} did not run: {exc}") from exc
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
        self.base = shellcmd.git(
            ["config", f"branch.{self.branch}.base"], ok=(0, 1)
        ).stdout.strip()
        self.slug = shellcmd.origin_slug(".")
        self.body = args.body_file or str(
            review_cache.cache_dir_for(".") / f"pr-body-{min(args.ticket)}.md"
        )
        self.pr = None

    def preflight(self):
        """What must hold before anything outward happens."""
        default = shellcmd.default_branch(".").removeprefix("origin/")
        if self.branch in ("", default) or self.branch == self.base:
            raise StepError(
                f"refusing: `{self.branch or 'detached HEAD'}` is no work branch"
            )
        if not self.slug:
            raise StepError("refusing: origin is not a github.com repo")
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
            self.pr = str(found[0]["number"])
            shellcmd.gh(
                ["pr", "edit", self.pr, "--repo", self.slug, "--body-file", self.body]
            )
            say("pr", f"pass: {found[0]['url']} (already open, body rewritten)")
            return
        command = ["pr", "create", "--repo", self.slug, "--head", self.branch]
        command += ["--title", self.args.title, "--body-file", self.body]
        if self.base:
            command += ["--base", self.base]
        url = shellcmd.gh(command).stdout.strip().splitlines()[-1:]
        found = re.search(r"/pull/(\d+)$", url[0]) if url else None
        if not found:
            raise StepError(f"gh pr create printed no PR URL: {url}")
        self.pr = found[1]
        say("pr", f"pass: {url[0]}")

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
                time.sleep(self.args.close_wait)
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
        common = shellcmd.git(
            ["rev-parse", "--path-format=absolute", "--git-common-dir"]
        ).stdout.strip()
        primary = str(Path(common).parent)
        status, out, err = script(
            ["merge-cleanup", "--repo", primary, self.branch, "--dry-run"]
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


def closing_numbers(listed, slug):
    """The issue numbers of this repo that the PR will close."""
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


def run_tail(args):
    done = 0
    try:
        tail = Tail(args)
        tail.preflight()
        for step, run in zip(
            STEPS,
            (
                tail.stale,
                tail.gate,
                tail.push,
                tail.open_pr,
                tail.settle,
                tail.closes,
                tail.cleanup,
            ),
            strict=True,
        ):
            run()
            done = STEPS.index(step) + 1
    except (
        StepError,
        shellcmd.CmdError,
        issue_tracker.TrackerError,
        review_cache.CacheDirError,
        json.JSONDecodeError,
    ) as exc:
        say(STEPS[done], f"FAIL: {exc}")
        if STEPS[done + 1 :]:
            print(f"not run: {', '.join(STEPS[done + 1 :])}")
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
    ap.add_argument("--checks-seconds", type=pr_settle.positive_seconds)
    ap.add_argument("--close-wait", type=float, default=CLOSE_WAIT)
    return run_tail(ap.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
