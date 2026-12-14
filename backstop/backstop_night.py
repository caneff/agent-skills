"""Reading one night: the `Night` of the tip, from the seam run locally or from
a CI repo's scheduled run. The outcomes are `backstop.py`'s docstring."""

import datetime
import os
import re
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE.parent / "common"))
sys.path.insert(0, str(_HERE.parent / "implement"))
sys.path.insert(0, str(_HERE.parent / "implement-spec"))
import scratch_run
from backstop_core import (
    GREEN,
    INCONCLUSIVE,
    RED,
    BackstopError,
    Night,
    asked,
    git,
    reported_runs_path,
    seam_log,
)
from closing_ticket import declaration
from scratch_run import one_line
from seam_declaration import command_of
from seam_listing import failing_suites

WALL_CLOCK_SECONDS = (
    3 * 60 * 60
)  # the seam's own bound; the helper's timeout is for its short calls
MAX_RUN_HOURS = 26
# Echoed before the seam in its worktree: what follows it in the log is the
# seam's own output, what precedes it `npm ci`'s.
SEAM_BEGINS = "backstop: the seam output begins here"


def run_in_scratch_tree(ctx, cmd, log, rev):
    """`scratch_run.run_in_scratch_tree` on `rev` under the seam's wall clock; any failure there
    is a `BackstopError`."""
    try:
        scratch_run.run_in_scratch_tree(ctx.root, rev, cmd, log, WALL_CLOCK_SECONDS)
    except scratch_run.ScratchError as exc:
        raise BackstopError(str(exc)) from exc


def seam_command(root, tip):
    """The `**Seam**` command `AGENTS.md` declares at `tip`. Raises
    `BackstopError` naming the gap."""
    try:
        text = git(["show", f"{tip}:AGENTS.md"], cwd=root)
    except BackstopError as exc:
        raise BackstopError(
            f"no AGENTS.md at {tip[:12]}: {one_line(exc, 150)}"
        ) from exc
    found = declaration(text)
    if found is None:
        raise BackstopError("AGENTS.md has no `## End-to-end seam` section")
    if "seam" not in found:
        raise BackstopError("AGENTS.md § End-to-end seam declares no `Seam` line")
    command = command_of(found["seam"])
    if not command:
        raise BackstopError("the `Seam` line names no command")
    return command


def reported_runs(ctx):
    try:
        with reported_runs_path(ctx).open() as f:
            return {x.strip() for x in f if x.strip()}
    except FileNotFoundError:
        return set()


_GH_LOG_PREFIX = re.compile(r"^[^\t]*\t[^\t]*\t(\d{4}-\d\d-\d\dT[\d:.]+Z ?)?")


def ci_night(ctx, workflow):
    """The `Night` of a repo with CI, read from the latest scheduled run of
    `workflow`; the log ref is the run's URL."""
    branch = ctx.default.split("/", 1)[-1]
    try:
        runs = asked(ctx.tracker.runs, workflow, branch)
    except BackstopError as exc:
        return Night(
            INCONCLUSIVE,
            None,
            f"the scheduled run could not be read: {one_line(exc, 200)}",
        )
    if not runs:
        return Night(INCONCLUSIVE, None, f"no scheduled run of {workflow} on {branch}")
    latest = runs[0]
    sha, url, run_id = (
        latest.get("headSha"),
        latest.get("url"),
        latest.get("databaseId"),
    )
    if latest.get("status") != "completed":
        return Night(
            INCONCLUSIVE,
            sha,
            f"the latest scheduled run {url} is `{latest.get('status')}`, not completed",
            url,
        )
    try:
        created = datetime.datetime.fromisoformat(
            latest["createdAt"].replace("Z", "+00:00")
        )
        age = datetime.datetime.now(datetime.UTC) - created
    except (KeyError, AttributeError, ValueError):
        return Night(
            INCONCLUSIVE,
            sha,
            f"the scheduled run {url} carries no readable `createdAt`",
            url,
        )
    if age > datetime.timedelta(hours=MAX_RUN_HOURS):
        return Night(
            INCONCLUSIVE,
            sha,
            f"the latest scheduled run {url} is from {latest['createdAt']}, "
            f"over {MAX_RUN_HOURS} hours ago",
            url,
        )
    try:
        git(["merge-base", "--is-ancestor", str(sha), ctx.default], cwd=ctx.root)
    except BackstopError:
        return Night(
            INCONCLUSIVE,
            None,
            f"the scheduled run {url} read {sha}, which is not on {ctx.default}",
            url,
        )
    conclusion = latest.get("conclusion")
    if conclusion == "success":
        return Night(GREEN, sha, None, url)
    if conclusion != "failure":
        return Night(
            INCONCLUSIVE, sha, f"the scheduled run {url} concluded `{conclusion}`", url
        )
    if str(run_id) in reported_runs(ctx):
        return Night(
            INCONCLUSIVE,
            sha,
            f"the latest scheduled run {url} failed and was already reported on an "
            "earlier night; no newer run has completed",
            url,
        )
    try:
        text = asked(ctx.tracker.run_failed_log, run_id)
    except BackstopError as exc:
        return Night(
            INCONCLUSIVE,
            sha,
            f"the scheduled run {url} failed, but its failed log could not be read: "
            f"{one_line(exc, 150)}",
            url,
        )
    log = seam_log(ctx)
    with log.open("w") as f:
        f.writelines(_GH_LOG_PREFIX.sub("", x) + "\n" for x in text.splitlines())
    failed, _ = failing_suites(log)
    if not failed:
        return Night(
            INCONCLUSIVE,
            sha,
            f"the scheduled run {url} failed, but its log names no `FAIL <suite>` line",
            url,
        )
    return Night(RED, sha, failed, url, run_id)


def seam_printed(log):
    """Whether the seam itself wrote anything to `log`, after `SEAM_BEGINS`.
    No marker (the seam never started) is nothing printed."""
    try:
        with log.open(errors="replace") as f:
            text = f.read()
    except OSError:
        return False
    _, marker, own = text.partition(SEAM_BEGINS + "\n")
    return bool(marker) and bool(own.strip())


def local_night(ctx, tip, jobs):
    try:
        cmd = seam_command(ctx.root, tip)
    except BackstopError as exc:
        return Night(
            INCONCLUSIVE, tip, f"the seam could not start: {one_line(exc, 200)}"
        )
    log = seam_log(ctx)
    ref = f"`{log}` on the machine the backstop ran on"
    os.environ["TESTS_JOBS"] = str(jobs)
    marked = f"echo '{SEAM_BEGINS}'\n{cmd}"
    try:
        run_in_scratch_tree(ctx, marked, log, rev=tip)
        exited = 0
    except BackstopError as exc:
        exited = one_line(str(exc).replace(marked, cmd), 200)
    failed, _ = failing_suites(log)
    if exited == 0:
        if failed:
            return Night(
                INCONCLUSIVE,
                tip,
                f"`{cmd}` exited 0 but its log names failing suites "
                f"({', '.join(failed)})",
                ref,
            )
        if not seam_printed(log):
            return Night(
                INCONCLUSIVE, tip, f"`{cmd}` exited 0 and printed nothing", ref
            )
        return Night(GREEN, tip, None, ref)
    if failed:
        return Night(RED, tip, failed, ref)
    return Night(
        INCONCLUSIVE,
        tip,
        f"{exited}, and its log ({log}) names no `FAIL <suite>` line",
        ref,
    )


def night(ctx, jobs, workflow):
    try:
        git(["fetch", "-q", "origin"], cwd=ctx.root)
        tip = git(["rev-parse", ctx.default], cwd=ctx.root)
    except BackstopError as exc:
        return Night(
            INCONCLUSIVE,
            None,
            f"the tip of {ctx.default} could not be read: {one_line(exc, 200)}",
        )
    if workflow:
        return ci_night(ctx, workflow)
    return local_night(ctx, tip, jobs)
