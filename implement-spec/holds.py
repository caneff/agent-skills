"""What holds a clump off a free slot: the files it owns, what it shares with
a live workspace or an earlier pick, the hold a ruling can ask for on that,
and the hub files two closures share. `loop.py` imports these and runs them.

Why each rule reads the way it does: `references/loop.md`.
"""


class LoopError(Exception):
    """The loop cannot proceed as asked. One stderr line, never a traceback:
    a controller needs the reason it is refused, not a stack."""


def owned(clump):
    """`(key, files)`: the field a clump's files are read from — its resolved
    closure where there is one, its named files where there is not — and the
    set it holds. `closure.py` emits `closure` only in the two modes that
    resolved one — in subtree mode there is no closure, and the exclusion
    below still has to read something.

    A value that is not a non-empty list of non-empty strings is refused
    rather than read: `set("shared.py")` is a set of six letters, which
    intersects no real path set, so a malformed closure would read as a clump
    colliding with nobody and put a second worker in a file a live workspace
    holds. Fails closed, as `closure.py` does one layer down (#891).
    """
    for key in ("closure", "files"):
        value = clump.get(key)
        if value is None:
            continue
        if (
            not isinstance(value, list)
            or not value
            or not all(isinstance(p, str) and p.strip() for p in value)
        ):
            raise LoopError(
                f"clump #{key_of(clump)}: {key} is not a list of paths: {value!r}"
            )
        return key, set(value)
    raise LoopError(f"clump #{key_of(clump)} names no files")


def paths(clump):
    """The files a clump owns; `owned` says where they are read from."""
    return owned(clump)[1]


def check_declared(clump):
    """Raises `LoopError` when a clump's files cannot be read (`owned`);
    returns nothing. For a caller that needs the refusal, not the files."""
    owned(clump)


def _contained(a, b):
    """The files of `b` that sit under a path `a` names as a directory: a
    ticket that lists `examples/hit-counts` holds the files beneath it. A
    path is read as a directory only when another path lies under it, so a
    file never contains anything."""
    return {q for p in paths(a) for q in paths(b) if q.startswith(p.rstrip("/") + "/")}


def overlap(a, b):
    """What holds one clump off a slot beside another: the files they share,
    and the files of one under a directory the other names. A shared parent
    directory holds nothing (#1695): disjoint files under one directory ran
    one slice at a time with the other slots idle. One rule for a live
    workspace and a same-tick pick: `references/loop.md` § The overlap rule
    and what it costs."""
    return sorted(paths(a) & paths(b) | _contained(a, b) | _contained(b, a))


def key_of(clump):
    """The clump's lowest ticket — the number its branch and workspace are
    named for."""
    return min(clump["tickets"])


def hold_for(clump, holds):
    """The reason a ruling asked this clump held on a shared file, or None. A
    clump is one worker over one set of files, so a hold request on any of its
    tickets covers it."""
    return next((holds[n] for n in sorted(clump["tickets"]) if n in holds), None)


def frontier(candidates, in_flight, holds=None):
    """`(candidates, in_flight, holds) -> {dispatchable, held, overlapped}`:
    which clumps may be dispatched right now, which a ruling holds off a live
    workspace, and which overlap one and are dispatched past it.

    `candidates` are already open, labelled, unclaimed and unblocked — that
    is `frontier.py`'s answer, not this one's — and already clumped by
    `closure.py`. A clump that `overlap`s a **live workspace's** closure is
    still dispatchable: two workers in one file cost the later lander a merge,
    which is cheaper than an idle slot (#2357; `references/loop.md`). The
    overlap is returned in `overlapped` so `loop.py` can say it. Only a hold
    request (`holds`, ticket to reason, from `runfile.py hold`) on one of the
    clump's tickets keeps it off the frontier: its collisions go in `held`,
    each carrying the workspace, what they overlap and the reason.
    """
    holds = holds or {}
    dispatchable, held, overlapped = [], [], []
    for clump in sorted(candidates, key=key_of):
        # Before the inner loop, so a clump whose closure failed to resolve
        # is refused with nothing in flight too — where there is no live
        # workspace to compare it against and the refusal would otherwise
        # never fire.
        check_declared(clump)
        collisions = []
        for live in in_flight:
            over = overlap(clump, live)
            if over:
                collisions.append(
                    {
                        "clump": clump,
                        "workspace": live["workspace"],
                        "holder": key_of(live),
                        "over": over,
                    }
                )
        reason = hold_for(clump, holds)
        if collisions and reason is not None:
            held.extend({**entry, "reason": reason} for entry in collisions)
        else:
            dispatchable.append(clump)
            overlapped.extend(collisions)
    return {"dispatchable": dispatchable, "held": held, "overlapped": overlapped}


def picks(state, free, holds=None):
    """`(picked, notes)`: the clumps to dispatch, taken from a frontier
    already read — widest closure first, ties broken by lowest ticket, every
    free slot at once — and what `loop.py` says about the rest: a clump the
    same-tick guard held (a hold request, entry carries `reason`) naming the
    earlier pick it `overlap`s, and a picked clump that overlaps a live
    workspace or an earlier pick, tagged `dispatched`. Without a hold request
    two overlapping candidates both go out in one tick. Sorted before the
    guard runs: why widest-first, and what it costs: `references/loop.md`.

    A caller reads the frontier once and passes it here, so the picks and
    what is said about the rest come from one read: two reads of one question
    can disagree while a worker lands between them.
    """
    if free <= 0:
        return [], []
    holds = holds or {}
    picked, notes = [], []
    # The tie-break is this sort's own key, not borrowed from `frontier`'s
    # pre-sort: a `state` built by some other caller must not silently lose
    # it.
    widest_first = sorted(
        state["dispatchable"], key=lambda c: (-len(paths(c)), key_of(c))
    )
    for clump in widest_first:
        # A clump picked a moment ago is in flight by the time the next one
        # starts, so the same overlap rule applies inside one tick. Unlike a
        # frontier collision, there is no live workspace to name: the holder
        # is another candidate picked this same tick, so the entry is tagged
        # `same_tick` explicitly rather than distinguished by which keys it
        # happens to carry.
        collisions = [
            {
                "clump": clump,
                "holder": key_of(earlier),
                "over": overlap(clump, earlier),
                "same_tick": True,
            }
            for earlier in picked
            if overlap(clump, earlier)
        ]
        reason = hold_for(clump, holds)
        if collisions and reason is not None:
            notes.append({**collisions[0], "reason": reason})
            continue
        # Past the free-slot cut the walk goes on so a held clump's collision
        # with a pick is still named; a clump that is not held is only out
        # of slots.
        if len(picked) < free:
            picked.append(clump)
            notes.extend(
                {**e, "dispatched": True}
                for e in [
                    *(e for e in state.get("overlapped", []) if e["clump"] is clump),
                    *collisions,
                ]
            )
    return picked, notes


def hubs(clumps):
    """The files two or more of these clumps' closures share — the hub files
    a landing has to touch for the whole queue's closures to have moved.

    A file in one closure is not a hub however central it looks: nothing else
    in the queue closes over it, so a landing that touches it changes no
    other candidate's answer.
    """
    seen, shared = set(), set()
    for clump in clumps:
        for path in paths(clump):
            if path in seen:
                shared.add(path)
            seen.add(path)
    return shared


def hub_landing(landed_files, hub_files):
    """Whether this landing's diff touched a hub, which is the one trigger
    for a **full** re-exploration.

    Every other landing gets the one-hop re-resolution of the next clump's
    own closure instead. Why one trigger and not a schedule:
    `references/loop.md`.
    """
    return bool(set(landed_files) & set(hub_files))


def re_explore(landed, candidates):
    """The line a landing that touched a hub asks for, else None."""
    hub_files = hubs(candidates)
    if not hub_landing(landed, hub_files):
        return None
    return "re-explore: this landing touched " + ", ".join(
        sorted(set(landed) & hub_files)
    )
