#!/usr/bin/env python3
"""`backstop.py --repo <checkout> --jobs <k> [--workflow <file>] [--notify
<cmd>]`: the nightly full run of one repo's seam.

Per change the lane runs only the repo's narrowed command; this is the one
full run, once a night. It fetches origin and reads the tip of
`origin/<default>`. A repo with CI is one whose caller names its full-gate
workflow with `--workflow <file>` (`ci.yml`): that workflow already ran the
full gate on GitHub on a daily schedule, so no seam runs locally and the night
is the latest scheduled run of that workflow on `<default>` (`gh run list
--workflow <file> --event schedule`), whatever its status. Without
`--workflow` the repo runs locally, whatever its workflows hold: its `**Seam**`
command (`AGENTS.md` § End-to-end seam), runs on the tip in a throwaway
worktree. Either way the night is one of three outcomes:

    green          the seam exited 0, printed something itself (`npm ci`'s
                   output before it does not count), and no line starts
                   `FAIL `: the tip is recorded as the last green sha.
                   A suite whose PASS line says it ran over its CPU budget
                   (`tests/all.sh` measures it and does not fail on it) is
                   printed and notified as such; the night stays green. A red
                   night prints them too, without a second notice. The same
                   holds for the always-on word count `tests/all.sh` prints
                   (`always-on: total <n> words, over its budget of <b>`, #2016)
                   and for a time budget the seam did not judge
                   (`time budget: NOT JUDGED: <why>`, #2071): the night counts
                   the nights in a row it was not judged, under `$BACKSTOP_DIR`
                   in `time-budget-unjudged-<owner>__<name>`, and names that
                   count. A judged night resets it; a seam that prints no
                   `time budget:` line leaves it as it was
    red            the seam exited non-zero and named its failing suites with
                   `FAIL <suite>` lines
    inconclusive   anything else: the repo's origin, its owner or its
                   `origin/HEAD` could not be read, no seam declared, the
                   worktree or the command could not start, a non-zero exit
                   with no `FAIL` line, an exit 0 that printed nothing or
                   printed a `FAIL`; for a CI repo, no scheduled run, a latest
                   one not yet completed, over `MAX_RUN_HOURS` old or on a sha
                   not on `<default>`, a conclusion other than success or
                   failure, a failure already reported on an earlier night, or
                   one whose failed log cannot be read or names no `FAIL` line;
                   and any exception the backstop did not expect, a failed
                   import of its neighbours included

A CI run's sha, not the tip, is what a green night records and what a red
night lists the merges up to. `MAX_RUN_HOURS` is 26: a daily schedule's latest
run is under 24 hours old plus GitHub's start delay, so an older one means the
run due since has not happened (dropped, or the schedule disabled after 60 days
without a push), and yesterday's result is not tonight's.

A red night files one `bug` + `ready-for-agent` ticket in the repo, naming the
failing suites, the merges since the last green sha (the first-parent commits
on `<default>` since it that carry a PR number, as a squash merge does) and,
under their own heading, the direct commits since it (those that name no PR),
and notifies. Each failing suite carries its selector verdict, read from the
last `selector:` comment that `implement/selector_check.py comment` left on
each merge's PR:

    hit       the suite is in at least one merge's listing
    miss      every merge has a listing and the suite is in none of them
    unknown   it is in no listing, but a merge has none (no comment, a
              `not checked` one, the old verdict format, comments that could
              not be read), there is no green sha to list merges from, or no
              PR merge landed since it

A direct commit is the non-code lane (only non-code ships directly on the
default branch), which runs no narrowed command, so it owes no listing and
does not make a verdict unknown. An unknown is never a miss: a merge whose
listing is absent may have selected the suite (class 1). The verdict of each
suite a ticket is filed for is appended to
`selector-verdicts-<owner>__<name>.jsonl` under `$BACKSTOP_DIR`, once per
filing so a repeat red night does not count its miss again; its `miss` rows
are the running count the notification states. A failing suite already named
by an open backstop ticket (one whose body carries the `<!-- backstop suites:
[...] -->` marker) is not filed again: a red night whose every failing suite
is named by one files nothing and notifies that it is still red, naming those
tickets. A red CI run, once filed or named that way, has its run id appended
to `reported-runs-<owner>__<name>`, so the same run read on a later night is
never reported again. An inconclusive night is notified and never recorded
green (`AGENTS.md` § Recurring defect classes, class 1). A failure to list the
open tickets, file one or notify is said on stderr and in the exit code, never
swallowed.

`--jobs <k>` is required, never `nproc`: it reaches the seam as `TESTS_JOBS`,
the job count `tests/all.sh` reads, so the full run never crowds the agents
sharing the box. A seam that ignores `TESTS_JOBS` is that repo's to fix.
`--notify` is the notifier, called as `<cmd> <title> <body>`; it defaults to
this repo's `flow/bin/notify-send`. The record is `last-green-<owner>__<name>`
under `$BACKSTOP_DIR` (default `~/.cache/backstop`), beside the night's log,
`full-seam-<owner>__<name>.log`. Only a repo whose origin owner is the `gh`
login is run: filing a ticket is outward-facing.

Exit 0 green, 1 red, 2 inconclusive, 3 when a red or inconclusive night's
ticket or notification, or a green night's over-budget notification, could not
be sent.
"""

import argparse
import os
import subprocess
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
# One line per directory, each spelled out, so `tests/suite-edges.py` sees the
# edge and a change there runs this directory's suites.
sys.path.insert(0, str(_HERE))
sys.path.insert(0, str(_HERE.parent / "common"))
# This script's modules are the `backstop_*.py` files beside it. The git and gh
# calls, the scratch-tree run, the origin slug and the default branch come from
# the shared helpers; the seam section's grammar has one copy too. A neighbour
# that no longer imports is an inconclusive night, said by `main`.
try:
    import owners
    import shellcmd
    import tracker as issue_tracker
    from backstop_core import (
        GREEN,
        RED,
        BackstopError,
        Ctx,
        asked,
        last_green_path,
        reported_runs_path,
        seam_log,
    )
    from backstop_night import night
    from backstop_seamlog import (
        always_on_overrun,
        always_on_uncounted,
        count_unjudged,
        over_budget,
        time_budget_line,
    )
    from backstop_ticket import (
        commits_since,
        file_ticket,
        open_backstop_tickets,
        record_verdicts,
        ticket_body,
        verdicts,
    )
    from scratch_run import one_line

    _IMPORT_ERROR = None
except Exception as exc:  # any import failure, reported by main
    _IMPORT_ERROR = exc


NOTIFY_SEND = str(_HERE.parent / "flow" / "bin" / "notify-send")
# Exit codes a failed import still needs; green and red come from `backstop_core`.
INCONCLUSIVE, UNSENT = 2, 3


def positive(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be a positive integer, got {text}")
    return value


def notify(cmd, title, body):
    """Send the notification; when it could not be sent, say why on stderr
    and return False. Needs nothing from the neighbours, so a failed import
    is still notified."""
    try:
        out = subprocess.run([cmd, title, body], capture_output=True, text=True)
        why = (
            None
            if out.returncode == 0
            else (out.stderr or out.stdout or f"exit {out.returncode}")
        )
    except OSError as exc:
        why = exc
    if why:
        print(
            f"backstop.py: notification not sent: {' '.join(str(why).split())[:200]}",
            file=sys.stderr,
        )
    return not why


def report_red(ctx, red, notifier):
    """File or name the ticket for a red `Night`, notify; the exit code."""
    tip, failed = red.sha, red.detail
    try:
        with last_green_path(ctx).open() as f:
            last = f.read().strip() or None
    except OSError:
        last = None
    title = f"backstop: {ctx.repo} red"
    try:
        named = open_backstop_tickets(ctx)
        new = [s for s in failed if s not in named]
        if new:
            since = commits_since(ctx, last, tip)
            judged = verdicts(ctx, last, since, failed)
            url = file_ticket(
                ctx,
                tip,
                failed,
                ticket_body(ctx, tip, last, failed, judged, red.ref, since),
            )
            body = f"{', '.join(failed)} failing at {tip[:12]}; filed {url}"
            try:
                misses = record_verdicts(ctx, tip, judged, new)
            except (OSError, ValueError) as exc:
                print(
                    f"backstop.py: selector verdicts not recorded: {one_line(exc, 200)}",
                    file=sys.stderr,
                )
                body += "; selector verdicts not recorded"
            else:
                body += f"; {misses} selector {'miss' if misses == 1 else 'misses'} on record"
        else:
            held = sorted({named[s] for s in failed})
            body = (
                f"still red: {', '.join(failed)} at {tip[:12]}, open in "
                + ", ".join(f"#{n}" for n in held)
            )
    except (BackstopError, ValueError, OSError) as exc:
        body = f"{', '.join(failed)} failing at {tip[:12]}; no ticket filed: {one_line(exc, 200)}"
        print(f"backstop.py: {body}", file=sys.stderr)
        notify(notifier, title, body)
        return UNSENT
    if red.run is not None:
        try:
            with reported_runs_path(ctx).open("a") as f:
                f.write(f"{red.run}\n")
        except OSError as exc:
            print(
                f"backstop.py: run {red.run} not recorded as reported: {one_line(exc, 200)}",
                file=sys.stderr,
            )
            body += f"; run {red.run} not recorded as reported"
    print(f"backstop: {body}")
    return RED if notify(notifier, title, body) else UNSENT


def report_inconclusive(repo, why, notifier):
    """Notify a night that is neither green nor red; the exit code."""
    print(f"backstop.py: {repo} inconclusive: {why}", file=sys.stderr)
    return (
        INCONCLUSIVE
        if notify(notifier, f"backstop: {repo} inconclusive", why)
        else UNSENT
    )


def backstop(args):
    """One night for `args.repo`; the exit code."""
    root = str(Path(args.repo).resolve())
    try:
        repo = shellcmd.origin_slug(root)
    except shellcmd.CmdError as exc:
        return report_inconclusive(
            args.repo,
            f"its origin could not be read: {one_line(exc, 200)}",
            args.notify,
        )
    if repo is None:
        return report_inconclusive(
            args.repo, "its origin is not a github.com repo", args.notify
        )
    try:
        login = asked(issue_tracker.GhTracker(repo).viewer_login)
    except BackstopError as exc:
        return report_inconclusive(
            repo, f"the `gh` login could not be read: {one_line(exc, 200)}", args.notify
        )
    try:
        owned = owners.is_owned(repo.split("/")[0], login)
    except owners.OwnersError as exc:
        return report_inconclusive(
            repo, f"ownership could not be read: {one_line(exc, 200)}", args.notify
        )
    if not owned:
        return report_inconclusive(
            repo,
            f"{repo} is not owned by {login} nor on the owned-owners list; the backstop "
            "files tickets only on the caller's own repos",
            args.notify,
        )
    try:
        default = shellcmd.default_branch(root)
    except shellcmd.CmdError as exc:
        return report_inconclusive(
            repo,
            f"origin/HEAD is not set, so the default branch is unknown: "
            f"{one_line(exc, 300)}",
            args.notify,
        )
    state_dir = Path(
        os.environ.get("BACKSTOP_DIR") or Path("~/.cache/backstop").expanduser()
    )
    state_dir.mkdir(parents=True, exist_ok=True)
    ctx = Ctx(root, repo, default, state_dir, issue_tracker.GhTracker(repo))
    result = night(ctx, args.jobs, args.workflow)
    # A CI night has no local log of its own (the one on disk is an earlier
    # failed run's), so it names none. A red night's seam stopped at its first
    # failure, so it names the overruns of the suites that ran before it.
    over = (
        []
        if args.workflow or result.outcome not in (GREEN, RED)
        else over_budget(seam_log(ctx))
    )
    for suite, cpu, budget in over:
        print(
            f"backstop: over CPU budget: {suite}: {cpu}s cpu over its {budget}s budget"
        )
    words = (
        None
        if args.workflow or result.outcome not in (GREEN, RED)
        else always_on_overrun(seam_log(ctx))
    )
    always = f"always-on {words[0]} words over its {words[1]} budget" if words else ""
    if words:
        print(f"backstop: always-on over budget: {words[0]} words against {words[1]}")
    elif (
        not args.workflow
        and result.outcome in (GREEN, RED)
        and always_on_uncounted(seam_log(ctx))
    ):
        print(
            "backstop: always-on word count was not taken (the checker failed to run)"
        )
    if result.outcome == GREEN:
        with last_green_path(ctx).open("w") as f:
            f.write(result.sha + "\n")
        print(f"backstop: {repo} green at {result.sha}")
        # One notice per green night, naming every reported number at once.
        heads, bodies = [], []
        if over:
            heads.append(
                f"{len(over)} {'suite' if len(over) == 1 else 'suites'} over "
                f"{'its' if len(over) == 1 else 'their'} CPU budget"
            )
            bodies.append("; ".join(f"{s}: {c}s against {b}s" for s, c, b in over))
        if words:
            heads.append(always)
            bodies.append(
                f"the always-on text is {words[0]} words against a budget of {words[1]}"
            )
        verdict = None if args.workflow else time_budget_line(seam_log(ctx))
        if verdict is not None:
            unjudged = count_unjudged(ctx, verdict)
            if unjudged:
                nights = f"{unjudged} {'night' if unjudged == 1 else 'nights'} in a row"
                why = verdict.removeprefix("NOT JUDGED: ")
                print(f"backstop: time budget not judged, {nights}: {why}")
                heads.append(f"time budget not judged {nights}")
                bodies.append(f"the time budget was not judged: {why}")
        if heads and not notify(
            args.notify,
            f"backstop: {repo} green, {', '.join(heads)}",
            "; ".join(bodies),
        ):
            return UNSENT
        return GREEN
    if result.outcome == RED:
        return report_red(ctx, result, args.notify)
    return report_inconclusive(
        repo, f"{result.detail} (at {result.sha or 'no tip read'})", args.notify
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--repo", required=True, help="the repo's checkout")
    parser.add_argument(
        "--jobs", type=positive, required=True, help="the seam's job count (TESTS_JOBS)"
    )
    parser.add_argument(
        "--workflow",
        help="the file name of the workflow that runs the full gate on a daily "
        "schedule; without it the seam runs here",
    )
    parser.add_argument(
        "--notify",
        default=NOTIFY_SEND,
        help="the notifier, called as <cmd> <title> <body>",
    )
    args = parser.parse_args(argv)
    if _IMPORT_ERROR is not None:
        return report_inconclusive(
            args.repo,
            f"backstop.py could not import its neighbours: "
            f"{type(_IMPORT_ERROR).__name__}: {_IMPORT_ERROR}",
            args.notify,
        )
    try:
        return backstop(args)
    except Exception as exc:  # a crash must not exit 1, the red code (class 1)
        why = " ".join(f"backstop.py crashed: {type(exc).__name__}: {exc}".split())[
            :300
        ]
        return report_inconclusive(args.repo, why, args.notify)


if __name__ == "__main__":
    sys.exit(main())
