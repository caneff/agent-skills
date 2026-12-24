#!/usr/bin/env python3
"""`drain.py [--repo <path>] [--once] [--max <n>] [--bundle-max <k>]
[--anchor <n>]`: work the `ready-for-agent` queue unattended, serially, one PR
at a time. The contract is `drain/CONTRACT.md`; this file is the entry point and
the top loop, the command line is `drain_cli.py`'s (`--stop` and `--resume`
included), and the steps are the `drain_*.py` modules beside it."""

import os
import signal
import sys
from pathlib import Path

for _dir in ("drain", "implement-spec", "implement", "common"):
    sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / _dir))

import drain_bundles
import drain_claims
import drain_cli
import drain_config
import drain_errors
import drain_finish
import drain_hold
import drain_landing
import drain_shell
import drain_spec
import drain_summary
import drain_work
import owners
import run_hold
import shellcmd
from scratch_run import one_line


def drain(ctx, limit, limit_name):
    """`Result`: what merged, what closed with no PR, what was handed over,
    the stop reason or `None`, the cause the drain ended on, and the ready tickets it
    passed over as `[(number, why)]`. `passed` is `None` when no queue could be
    read for it, and `unread` then says why. `limit` counts tickets;
    `limit_name` is how a reached limit is worded, e.g. `--max 3`."""
    prog, stop = drain_bundles.Progress(ctx.want), None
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
            pick = drain_bundles.next_anchor(ctx, prog)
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
                drain_bundles.pass_over(prog, anchor, exc, spec)
                continue
            prog.skipped.clear()
            if wanted:  # dispatched: it is the first bundle `--anchor` asked for
                prog.want = None
            stop = drain_bundles.record_bundle(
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
        if prog.cause == drain_bundles.READ_FAILED_CAUSE and not (
            prog.merged or prog.closed or prog.handed or prog.deferred
        ):  # nothing was judged or built: not an empty queue
            stop = (
                f"{drain_bundles.READ_FAILED_CAUSE} for any ready ticket: "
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
            f"{drain_bundles.READ_FAILED_CAUSE} for it: {skipped[n]}"
            if n in skipped
            else prog.refused.get(n, f"ready, not started ({cause})"),
        )
        for n, _, _ in queue
        if n not in worked and n not in listed
    ], None


def main(argv):
    args = drain_cli.parse(argv)
    if args.all:  # names no checkout
        return drain_hold.command(args, None, None)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    try:
        # The primary checkout, even when --repo is a linked worktree: workers,
        # their herdr agent names and `merge-cleanup` are all keyed on it.
        common = drain_shell.git(
            ["rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=args.repo
        )
        root = str(Path(common).parent)
        repo = drain_shell.origin_slug(root)
        if args.stop or args.resume:
            return drain_hold.command(args, repo, root)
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

    def run():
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

    return drain_hold.guarded(repo, root, run)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
