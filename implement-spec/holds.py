"""What holds a clump off a free slot: the files it owns, what it shares with
a live workspace or an earlier pick, the waivers that take it past that, and
the hub files two closures share. `loop.py` imports these and runs them.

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
    workspace and a same-tick pick: `references/loop.md` § The exclusion rule
    and what it costs."""
    return sorted(paths(a) & paths(b) | _contained(a, b) | _contained(b, a))


def key_of(clump):
    """The clump's lowest ticket — the number its branch and workspace are
    named for."""
    return min(clump["tickets"])


def waiver_for(clump, waivers):
    """The shared-file waiver covering this clump, or None. A clump is one
    worker over one set of files, so a waiver on any of its tickets covers
    it."""
    return next((waivers[n] for n in sorted(clump["tickets"]) if n in waivers), None)


def frontier(candidates, in_flight, waivers=None):
    """`(candidates, in_flight, waivers) -> {dispatchable, held, waived}`:
    which clumps may be dispatched right now, and which are held by a live
    workspace and by what.

    `candidates` are already open, labelled, unclaimed and unblocked — that
    is `frontier.py`'s answer, not this one's — and already clumped by
    `closure.py`. What this adds is the rule neither of those can see: a
    clump that `overlap`s a **live workspace's** closure is off the
    frontier, because dispatching it puts two workers in one file. Held
    clumps carry the workspace and what they overlap, so a controller can
    say which worker is holding what. A clump with a shared-file waiver
    (`waivers`, ticket to reason) is never held: its collisions go in
    `waived`, each with the reason.
    """
    waivers = waivers or {}
    dispatchable, held, waived = [], [], []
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
        reason = waiver_for(clump, waivers)
        if collisions and reason is None:
            held.extend(collisions)
        else:
            dispatchable.append(clump)
            waived.extend({**entry, "waived": reason} for entry in collisions)
    return {"dispatchable": dispatchable, "held": held, "waived": waived}


def picks(state, free, waivers=None):
    """`(picked, held)`: the clumps to dispatch, taken from a frontier
    already read — widest closure first, ties broken by lowest ticket, every
    free slot at once — and every clump the same-tick guard skipped, each
    naming the earlier pick it `overlap`s. The walk goes past the free
    slots, so a clump beyond the cut that collides with a pick is held too;
    one that collides with nothing is in neither list. Sorted before the
    guard runs: why widest-first, and what it costs: `references/loop.md`.

    A caller reads the frontier once and passes it here, so the picks and
    what is holding the rest come from one read: two reads of one question
    can disagree while a worker lands between them.
    """
    if free <= 0:
        return [], []
    waivers = waivers or {}
    picked, held = [], []
    # The tie-break is this sort's own key, not borrowed from `frontier`'s
    # pre-sort: a `state` built by some other caller must not silently lose
    # it.
    widest_first = sorted(
        state["dispatchable"], key=lambda c: (-len(paths(c)), key_of(c))
    )
    for clump in widest_first:
        # A clump picked a moment ago is in flight by the time the next one
        # starts, so the same exclusion applies inside one tick. Candidates
        # that collide with each other are normally one clump already — this
        # is the guard for the case where they are not. Unlike a frontier
        # collision, there is no live workspace to name: the holder is
        # another candidate picked this same tick, so the held entry is
        # tagged `same_tick` explicitly rather than distinguished by which
        # keys it happens to carry.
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
        reason = waiver_for(clump, waivers)
        if collisions and reason is None:
            held.append(collisions[0])
            continue
        # Past the free-slot cut the walk goes on so a collision with a pick
        # is still named; a clump that collides with nothing is only out
        # of slots, not held.
        if len(picked) < free:
            picked.append(clump)
            # Past a hold only once it is picked, from a live workspace or
            # an earlier pick: said, so no dispatch does it silently.
            held.extend(e for e in state.get("waived", []) if e["clump"] is clump)
            held.extend({**e, "waived": reason} for e in collisions)
    return picked, held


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
