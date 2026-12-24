#!/usr/bin/env python3
"""`drain.py [--repo <path>] [--once] [--max <n>] [--bundle-max <k>]
[--anchor <n>]`: work the `ready-for-agent` queue unattended, serially, one PR
at a time. The contract is `drain/CONTRACT.md`; this file is the CLI and the
top loop, and the steps are the `drain_*.py` modules beside it."""

import argparse
import os
import signal
import sys
from pathlib import Path

for _dir in ("drain", "implement-spec", "implement", "common"):
    sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / _dir))

import drain_claims
import drain_config
import drain_errors
import drain_finish
import drain_landing
import drain_shell
import drain_spec
import drain_summary
import drain_work
import main_red
import owners
import run_hold
import shellcmd
from scratch_run import one_line


def consecutive_failure_stop(ctx, failures, handed=()):
    """The stop reason once `failures` bundles in a row went to Chris, else `None`. `handed`
    is every bundle handed over so far, `(tickets, reason)`."""
    if failures < drain_config.MAX_CONSECUTIVE_FAILURES:
        return None
    red = [r for _, r in handed[-failures:] if isinstance(r, drain_errors.SeamReason)]
    on_main = list(dict.fromkeys(n for r in red for n in r.on_main))
    if on_main:
        only_pr = list(dict.fromkeys(n for r in red for n in r.only_pr))
        theirs = f"; red only on the PRs: {main_red.names(only_pr)}" if only_pr else ""
        return (
            f"{failures} bundles in a row went to Chris; already red on main: "
            f"{main_red.names(on_main)}{theirs} (fix main first). Logs in {ctx.log_dir}."
        )
    also = (
        " The gate command also exited non-zero on main; check main."
        if any(r.main_failed for r in red)
        else ""
    )
    return (
        f"{failures} bundles in a row went to Chris; the environment is the likelier "
        f"cause (auth, quota, herdr, implement-dispatch). Check `herdr agent list` and the "
        f"logs in {ctx.log_dir}.{also}"
    )


class Progress:
    """What one drain has done and seen so far: the state `next_anchor` and
    `record_bundle` read and write, so the loop body holds none of it."""

    def __init__(self, want):
        self.merged, self.closed, self.handed = [], [], []
        # anchor -> its `DEFERRED` result while its PR waits; its anchor stays in `ended` until
        # nothing else is startable (#2035, #3243)
        self.deferred = {}
        # the deferred anchors owed a recheck: another bundle has ended, in anything but a
        # deferral, since each was last deferred
        self.recheck = set()
        # anchor -> why `implement-dispatch` could not read GitHub for it: left out of the pick
        # until another bundle has ended, so a ticket the read failed on is tried again later
        # in the run, never in a loop (#2133)
        self.skipped = {}
        # ticket -> why it was not started (`implement-dispatch` refused it, or its branch has an
        # open PR), kept all drain: its answer does not change by asking again (#3210)
        self.refused = {}
        # anchor -> why an in-flight ticket was skipped (other backend with no open PR, or
        # unreadable run file), kept all drain so resumable passes it once (#3018)
        self.mixed = {}
        self.failures, self.done, self.want = 0, 0, want
        self.preflight = False  # the `unresolved at start:` lines are out
        # the PR `next_anchor` chose to land
        self.landing = None
        self.tries = []  # the failed tries of the bundle in flight, for its hand-over
        # `(repo, head sha)` whose failed checks were re-run: once each per drain
        self.reran = set()
        # spec -> where it stands; the specs with nothing to work until another bundle ends
        self.specs, self.parked = {}, set()
        self.started = []  # the tickets of a bundle whose start line is out and whose end line is not
        self.told = set()  # stranded slices already named this drain
        # the anchors this drain has taken up: added before `work()`, so none is taken twice, bar a
        # deferred one `release_deferred` lets go
        self.ended = set()
        self.cause, self.seen = (
            None,
            None,
        )  # the cause the drain ended on, and the last queue read `(queue, waiting, passed)`


# The cause a drain ends on when every startable ticket was passed over because
# `implement-dispatch` could not read GitHub for it: none of them was judged.
READ_FAILED_CAUSE = "dispatch could not read GitHub"


def release_deferred(prog):
    """Let the lowest deferred anchor owed a recheck be taken again, `False` when none is. One
    at a time: a ticket its merge unblocks is worked before the next recheck."""
    if not prog.recheck:
        return False
    anchor = min(prog.recheck)
    prog.recheck.remove(anchor)
    prog.ended.discard(anchor)
    prog.parked.clear()  # a slice is taken through its spec
    return True


def next_anchor(ctx, prog):
    """`(anchor, kind, resumed, others)` for the next bundle, or `None` when the
    queue holds nothing startable (`prog.cause` then says which). A resumable
    anchor comes first; otherwise the queue is read, `--anchor` is put first and
    the head is noted. With nothing startable, a deferred PR is rechecked first
    (`release_deferred`)."""
    while True:
        taken, mixed = drain_claims.resumable(
            ctx,
            prog.ended
            | set(prog.skipped)
            | set(prog.mixed)
            | set(prog.refused)
            | prog.parked,
        )
        prog.mixed.update(mixed)
        if taken is not None:
            drain_work.preflight_for_resume(ctx, prog)
            anchor, kind = taken
            return anchor, kind, True, []
        queue, waiting, stranded, candidates, passed, _ = drain_work.survey(ctx)
        prog.seen = (queue, waiting, passed)
        drain_work.say_unresolved(ctx, prog, passed)
        # a deferred landing keeps its ready label, and its workspace may be gone
        candidates = [
            c
            for c in candidates
            if c[0] not in prog.refused and c[0] not in prog.deferred
        ]
        startable = {
            c[0] for c in candidates
        }  # a kept workspace is no anchor and no clump member
        for n, why in stranded:
            if n not in prog.told:  # every exit names them, once
                prog.told.add(n)
                drain_shell.say(f"stranded: #{n}, {why}")
        prog.landing = drain_landing.find(ctx, queue, prog.ended, prog.want)
        if prog.landing:
            return prog.landing.anchor, drain_config.TICKET, True, []
        unread = bool(candidates) and all(c[0] in prog.skipped for c in candidates)
        candidates = [c for c in candidates if c[0] not in prog.skipped]
        if not candidates:
            if release_deferred(prog):
                continue
            drain_work.say_waiting(n for n in waiting if n not in prog.specs)
            if not queue and not set(prog.skipped) & set(prog.specs):
                prog.cause = "queue empty"
            elif (
                unread or not queue
            ):  # nothing left but a slice GitHub was not read for
                prog.cause = READ_FAILED_CAUSE
            else:
                prog.cause = "no startable ticket"
            prog.seen = (queue, [], passed)  # named just above
            return None
        if prog.want:
            if not any(t[0] == prog.want for t in candidates):
                raise drain_errors.DrainStop(
                    f"--anchor #{prog.want} left the ready queue before drain reached it"
                )
            candidates = drain_claims.put_first(
                candidates, prog.want
            )  # `drain` clears it once dispatched
        anchor, _, kind = candidates[0]
        try:
            why = drain_claims.kept_for_pr(ctx, anchor, kind)
        except drain_errors.ReadFailed as exc:
            pass_over(prog, anchor, exc)
            continue
        if why:
            pass_over(prog, anchor, drain_errors.TicketRefused(why))
            continue
        others = [
            (n, title)
            for n, title, k in queue
            if k == drain_config.TICKET and n != anchor and n in startable
        ]
        if drain_claims.note_anchor(ctx, anchor, kind):
            return anchor, kind, False, others
        if anchor == prog.want:
            raise drain_errors.DrainStop(
                f"--anchor #{anchor} could not be claimed (taken, closed or no longer "
                "ready) before drain reached it"
            )


def pass_over(prog, anchor, exc, spec=None):
    """File `anchor`, never worked, as passed over for `exc`: a `TicketRefused` for the rest of
    the drain, a `ReadFailed` until another bundle has ended. `spec` is the spec whose slice it
    is. The ticket `--anchor` names is not swapped for another (#2301): the drain stops."""
    refused = isinstance(exc, drain_errors.TicketRefused)
    if spec and not refused:
        prog.specs[spec] = f"dispatch could not read GitHub: {exc}"
    if prog.want and prog.want in (anchor, spec):
        at = f"slice #{anchor}: " if anchor != prog.want else ""
        raise drain_errors.DrainStop(
            f"--anchor #{prog.want} could not be dispatched: {at}{exc}"
        ) from None
    if refused:
        prog.refused[anchor] = str(exc)
    else:
        prog.skipped[spec or anchor] = str(exc)
    prog.ended.discard(anchor)  # the exit's passed-over list names it
    again = "" if refused else "  (tried again after the next bundle)"
    drain_shell.say(f"passed over: #{anchor} {exc}{again}")


def record_bundle(ctx, prog, anchor, kind, results, reason, bundle=None):
    """Say how the bundle ended and file it: its results as merged or closed, or,
    when it failed, hand it to Chris. Returns the stop reason when the failures
    in a row reach the limit, else `None`. A deferred bundle counts toward no
    limit and leaves the failure count alone; any other outcome owes every
    deferred PR a recheck (`release_deferred`). `bundle` is the tickets of a landing,
    handed over whole."""
    if results and results[0]["outcome"] == drain_finish.DEFERRED:
        result = results[0]
        drain_shell.say(
            f"bundle ended: {drain_shell.refs(result['tickets'])}  deferred: {result['line']}"
            + (f" ({result['note']})" if result["note"] else "")
        )
        prog.started.clear()
        prog.deferred[anchor] = result
        return None
    prog.deferred.pop(anchor, None)
    prog.recheck = set(prog.deferred)
    prog.parked.clear()
    if results:
        for result in results:
            if result["outcome"] == drain_finish.MERGED:
                drain_shell.say(
                    f"bundle ended: {drain_shell.refs(result['tickets'])}  merged  {result['via']}  {result['sha']}"
                )
            else:
                drain_shell.say(
                    f"bundle ended: {drain_shell.refs(result['tickets'])}  {result['via']}"
                )
            if result["note"]:  # said now: a drain killed before its summary keeps it
                drain_shell.say(
                    f"note: {drain_shell.refs(result['tickets'])}  {result['note']}"
                )
            (
                prog.merged if result["outcome"] == drain_finish.MERGED else prog.closed
            ).append(result)
        prog.started.clear()
        # a finish closes its slices too, each counted when it landed on the spec's branch
        worked = (
            1 if kind == drain_config.SPEC else sum(len(r["tickets"]) for r in results)
        )
        prog.done, prog.failures = prog.done + worked, 0
        # A failed deploy stops the run after the merges already made (#1726).
        stops = [drain_finish.say_deploy(result) for result in results]
        return next((stop for stop in stops if stop), None)
    bundle = drain_work.hand_to_chris(ctx, anchor, reason, kind, prog.tries, bundle)
    drain_shell.say(
        f"bundle ended: {drain_shell.refs(bundle)}  handed to Chris: {reason}"
    )
    prog.started.clear()
    prog.handed.append((bundle, reason))
    prog.done = prog.done + len(bundle)
    prog.failures = (
        0 if isinstance(reason, drain_errors.DoorReason) else prog.failures + 1
    )
    return consecutive_failure_stop(ctx, prog.failures, prog.handed)


def drain(ctx, limit, limit_name):
    """`Result`: what merged, what closed with no PR, what was handed over,
    the stop reason or `None`, the cause the drain ended on, and the ready tickets it
    passed over as `[(number, why)]`. `passed` is `None` when no queue could be
    read for it, and `unread` then says why. `limit` counts tickets;
    `limit_name` is how a reached limit is worded, e.g. `--max 3`."""
    prog, stop = Progress(ctx.want), None
    try:
        # refuse before any work, and not only when the loop gets there; a spec already in
        # progress is found by `resumable`
        if prog.want and not drain_spec.in_progress(ctx, prog.want):
            queue, waiting, _, candidates, passed, behind = drain_work.survey(ctx)
            prog.seen = (queue, waiting, passed)
            drain_work.say_unresolved(ctx, prog, passed)
            drain_claims.refuse_behind(prog.want, behind)
            if not any(t[0] == prog.want for t in candidates) and dict(passed).get(
                prog.want, ""
            ).startswith(drain_config.HELD_SPEC_REASONS):
                raise drain_errors.DrainError(
                    f"--anchor #{prog.want} is passed over: {dict(passed)[prog.want]}"
                )
            drain_claims.put_first(candidates, prog.want)
        while prog.done < limit:
            pick = next_anchor(ctx, prog)
            if pick is None:
                break
            anchor, kind, resumed, others = pick
            landing, prog.landing = prog.landing, None
            prog.tries.clear()
            wanted, spec, bundle_ctx = anchor == prog.want, None, ctx
            try:
                if kind == drain_config.SPEC:  # its next slice, or its finish
                    spec, others = anchor, []
                    anchor, kind, resumed, bundle_ctx, _ = drain_spec.take(
                        ctx, prog, spec, resumed
                    )
                    if anchor is None:
                        if wanted:  # not swapped for another ticket (#2301)
                            raise drain_errors.DrainStop(
                                f"--anchor #{spec} has nothing to start: {prog.specs[spec]}"
                            )
                        continue
                prog.ended.add(anchor)
                if landing:  # no worker
                    results, reason = drain_landing.land(
                        bundle_ctx, landing, prog.started, prog.reran, prog.tries
                    )
                else:
                    results, reason = drain_work.work(
                        bundle_ctx,
                        anchor,
                        others,
                        resumed,
                        prog.started,
                        kind,
                        prog.reran,
                        prog.tries,
                    )
            except drain_errors.MixedBackend as exc:
                prog.mixed[anchor] = str(exc)
                prog.started.clear()
                drain_shell.say(f"passed over: #{anchor} {exc}")
                continue
            except (drain_errors.ReadFailed, drain_errors.TicketRefused) as exc:
                pass_over(prog, anchor, exc, spec)
                continue
            prog.skipped.clear()
            if wanted:  # dispatched: it is the first bundle `--anchor` asked for
                prog.want = None
            stop = record_bundle(
                bundle_ctx,
                prog,
                anchor,
                kind,
                results,
                reason,
                landing and landing.tickets,
            )
            if spec:
                prog.specs[spec] = drain_spec.after_bundle(spec, anchor, results)
            if stop:
                break
        else:
            prog.cause = f"{limit_name} reached"
        if prog.cause == READ_FAILED_CAUSE and not (
            prog.merged or prog.closed or prog.handed or prog.deferred
        ):  # nothing was judged or built: not an empty queue
            stop = (
                "every ready ticket's dispatch could not read GitHub for it: "
                + "; ".join(f"#{n} {why}" for n, why in prog.skipped.items())
            )
    except (
        drain_errors.DrainStop,
        drain_errors.DrainError,
    ) as exc:  # a refusal or a tracker failure, said as it is
        stop = str(exc)
    except Exception as exc:  # the summary of what landed must still print
        stop = f"unexpected {type(exc).__name__}: {one_line(exc)}"
    if prog.started:
        drain_shell.say(
            f"bundle ended: {drain_shell.refs(prog.started)}  stopped: {stop}"
        )
    if stop:
        prog.cause = "stopped"
    drain_finish.drop_settled_deferred(ctx, prog)
    return drain_work.Result(
        prog.merged,
        prog.closed,
        prog.handed,
        list(prog.deferred.values()),
        stop,
        prog.cause,
        *passed_at_exit(ctx, prog),
        prog.specs,
    )


def passed_at_exit(ctx, prog):
    """`(passed, unread)`: the ready tickets this drain passed over, read fresh at
    an exit that left work behind (a limit, or no queue read yet) so a list
    from the start of an hours-long drain is not reported as current; a stopped
    drain, whose environment may be failing, keeps its last read. Ready tickets
    this drain never started carry the cause as their reason."""
    cause, seen = prog.cause, prog.seen
    worked = (
        set(prog.ended)
        | set(prog.specs)
        | {n for r in prog.merged + prog.closed for n in r["tickets"]}
        | {n for b, _ in prog.handed for n in b}
    )
    fresh = cause != "stopped" and (seen is None or cause.endswith("reached"))
    unread = None
    if fresh:
        try:
            queue, waiting, _, _, passed, _ = drain_work.survey(ctx, retry=False)
        except drain_errors.DrainError as exc:
            seen, unread = (
                None,
                f"not read (the queue could not be listed at exit: {one_line(exc, 150)})",
            )
        else:
            seen = (queue, waiting, passed)
    if seen is not None:  # specs the loop's own break did not already name
        drain_work.say_waiting(n for n in seen[1] if n not in prog.specs)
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
            else prog.refused.get(n, f"ready, not started ({cause})"),
        )
        for n, _, _ in queue
        if n not in worked and n not in listed
    ], None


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
    parser.add_argument("--bundle-max", type=positive, default=drain_config.BUNDLE_MAX)
    parser.add_argument(
        "--anchor",
        type=positive,
        default=None,
        help="start the first bundle from this ticket, not the oldest ready one",
    )
    parser.add_argument(
        "--backend", choices=drain_config.BACKENDS, default=None, help="claude or agy"
    )
    args = parser.parse_args(argv)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        # The primary checkout, even when --repo is a linked worktree: workers,
        # their herdr agent names and `merge-cleanup` are all keyed on it.
        common = drain_shell.git(
            ["rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=args.repo
        )
        root = str(Path(common).parent)
        repo = drain_shell.origin_slug(root)
        issues = run_hold.Tracker(
            repo
        )  # `GhTracker` and the PR-files read the hold makes
        login = drain_shell.asked(issues.viewer_login)
        try:
            owned = owners.is_owned(repo.split("/")[0], login)
        except owners.OwnersError as exc:
            raise drain_errors.DrainError(
                f"{repo}: {exc}; drain only runs on the caller's own repos"
            ) from exc
        if not owned:
            raise drain_errors.DrainError(
                f"{repo} is not owned by {login} nor on the owned-owners list; "
                "drain only runs on the caller's own repos"
            )
        default = shellcmd.default_branch(root)
        log_dir = os.environ.get("DRAIN_LOG_DIR") or str(
            Path("~/.cache/drain").expanduser()
        )
        Path(log_dir).mkdir(parents=True, exist_ok=True)
    except (drain_errors.DrainError, shellcmd.CmdError) as exc:
        print(f"drain.py: {exc}", file=sys.stderr)
        return 1
    limit = 1 if args.once else (args.max or sys.maxsize)
    limit_name = "--once" if args.once else f"--max {args.max}"
    with run_hold.drain_mark():  # a machinery merge elsewhere waits on this drain
        run_ = drain(
            drain_config.Ctx(
                root,
                repo,
                default,
                log_dir,
                args.bundle_max,
                args.anchor,
                issues,
                args.backend or drain_config.default_backend(),
            ),
            limit,
            limit_name,
        )
    drain_shell.say(drain_summary.summary(run_))
    return 1 if run_.stop else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
