"""Which bundle `drain` takes next, and how each one ended: `Progress` holds what one run has
done and seen, `next_anchor` picks from it, and `record_bundle` and `pass_over` file the
outcome."""

import drain_claims
import drain_config
import drain_errors
import drain_finish
import drain_landing
import drain_shell
import drain_work
import main_red


def consecutive_failure_stop(ctx, failures, handed=()):
    """The stop reason once `failures` bundles in a row went to Chris, else `None`. `handed`
    is every bundle handed over so far, `(tickets, reason)`."""
    if failures < drain_config.MAX_CONSECUTIVE_FAILURES:
        return None
    red = [r for _, r in handed[-failures:] if r.on_main or r.only_pr or r.main_failed]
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
    """What one drain has done and seen so far: one record the whole run shares. `next_anchor`,
    `pass_over` and `record_bundle` keep it here; the loop in `drain.py` and the steps it calls
    (`drain_spec`, `drain_work`, `drain_finish`) read and write it too."""

    def __init__(self, want):
        self.merged, self.closed, self.handed = [], [], []
        # anchor -> its `DEFERRED` result while its PR waits; its anchor stays in `ended` until
        # nothing else is startable (#2035, #3243)
        self.deferred = {}
        # the deferred anchors owed a recheck: another bundle has ended, in anything but a
        # deferral, since each was last deferred
        self.recheck = set()
        # anchor -> why GitHub could not be read for it: left out of the pick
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
# GitHub could not be read for it: none of them was judged.
READ_FAILED_CAUSE = "GitHub could not be read"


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
        # a deferred landing's tickets keep their ready label
        waits = {n for r in prog.deferred.values() for n in r["tickets"]}
        candidates = [
            c for c in candidates if c[0] not in prog.refused and c[0] not in waits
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
    if spec:
        what = "not started" if refused else READ_FAILED_CAUSE
        prog.specs[spec] = f"{what}: {exc}"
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
    failure = reason if isinstance(reason, drain_errors.Failure) else drain_errors.Failure(reason)
    bundle = drain_work.hand_to_chris(ctx, anchor, failure, kind, prog.tries, bundle)
    drain_shell.say(
        f"bundle ended: {drain_shell.refs(bundle)}  handed to Chris: {failure}"
    )
    prog.started.clear()
    prog.handed.append((bundle, failure))
    prog.done = prog.done + len(bundle)
    prog.failures = 0 if failure.door else prog.failures + 1
    return consecutive_failure_stop(ctx, prog.failures, prog.handed)
