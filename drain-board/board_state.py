"""The page's state, computed from a sources snapshot. Pure: no clock, no disk, no gh.
Everything the page shows is decided here."""

import calendar
import re
import time

WINDOW_DAYS = 3
# Where a URL ends is the page's rule too (`linkifyReason` in render.mjs): keep the two alike.
URL = re.compile(r"https?://[^\s`)]*[^\s`).,;:!?]")
PATH = re.compile(r"(?<![\w/])((?:~|/)[\w.@+-]*(?:/[\w.@+-]+)+\.[A-Za-z0-9]{1,5})")
CMD = re.compile(r"`(! [^`]+)`")


def epoch(stamp):
    return calendar.timegm(time.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ"))


def tickets(text):
    return [int(n) for n in re.findall(r"#(\d+)", text)]


def bundle_tickets(body):
    """The tickets a `bundle started:` body names as its own: drain writes
    `#N <title>; #N <title>`, so a ticket is the leading `#N` or one after `; `. A `(#N)`
    inside a title is a mention, not a member. Each once."""
    own = [int(n) for n in re.findall(r"(?:^|; )#(\d+) ", body)]
    return list(dict.fromkeys(own))


def ended_at(job):
    """Epoch seconds the drain last did anything: its exit file's `ended=`, else its last line."""
    stamp = (job["exit"] or {}).get("ended") or (
        job["progress"][-1][0] if job["progress"] else ""
    )
    try:
        return epoch(stamp)
    except ValueError:
        return None


def bundle_lines(progress):
    """Drain's `bundle started:` and `bundle ended:` lines, parsed here only: `("started",
    stamp, text)` with the pane or host-session tail cut, and `("ended", stamp, ticket
    numbers, outcome text)`."""
    for at, text in progress:
        if text.startswith("bundle started:"):
            body = text[len("bundle started:") :].strip()
            yield "started", at, re.split(r"\s{2}(?:pane|host session) ", body)[0]
        elif text.startswith("bundle ended:"):
            head, _, rest = text[len("bundle ended:") :].strip().partition("  ")
            yield "ended", at, tickets(head), rest


def outcomes(progress):
    """`(open bundle, its start stamp, ended)`: the open bundle's `{tickets, title}` and the
    stamp of its `bundle started:` line, both None when none is open, and each ended bundle
    as `(tickets, outcome text, stamp)`."""
    open_bundle, began, ended = None, None, []
    for kind, at, *rest in bundle_lines(progress):
        if kind == "started":
            body = rest[0]
            open_bundle = {
                "tickets": bundle_tickets(body),
                "title": re.sub(r"^(#\d+ )+", "", body),
            }
            began = at
        else:
            ended.append((rest[0], rest[1], at))
            open_bundle, began = None, None
    return open_bundle, began, ended


PULL = re.compile(r"(https?://\S*/pull/(\d+))")


OUTCOMES = {"merged": "merged", "handed to Chris": "handed", "deferred": "deferred"}


def done_bundles(progress):
    """Each bundle that ended merged, handed to Chris or deferred, newest first:
    `{tickets, title, outcome, pr, url, at}`, `at` the epoch it ended. `pr` and `url` are None
    when its line names no pull request (a bundle handed over with no PR); the title is the
    one its `bundle started:` line gave."""
    titles, out = {}, []
    for kind, at, *fields in bundle_lines(progress):
        if kind == "started":
            for part in fields[0].split("; "):
                m = re.match(r"#(\d+) (.*)$", part)
                if m:
                    titles.setdefault(int(m.group(1)), m.group(2))
            continue
        ts, rest = fields
        outcome = next((v for k, v in OUTCOMES.items() if rest.startswith(k)), None)
        if outcome is None:
            continue
        found = PULL.search(rest)
        out.append(
            {
                "tickets": ts,
                "title": titles.get(ts[0], "") if ts else "",
                "outcome": outcome,
                "pr": int(found.group(2)) if found else None,
                "url": found.group(1) if found else None,
                "at": epoch(at),
            }
        )
    return out[::-1]


def merges_of(jobs):
    """`{repo path: {(epoch it ended, its tickets)}}` of every merged bundle the jobs'
    progress holds."""
    out = {}
    for job in jobs:
        for b in done_bundles(job["progress"]):
            if b["outcome"] == "merged":
                out.setdefault(job["repo"], set()).add((b["at"], tuple(b["tickets"])))
    return out


def links(*texts):
    seen = []
    for text in texts:
        for m in PATH.findall(
            URL.sub("", CMD.sub("", text or ""))
        ):  # a command's own paths and a URL's own path are not files to read
            if m not in seen:
                seen.append(m)
    return seen


def lines_of(reason):
    """The merge, deploy and cleanup lines a hand-over reason carries as `! ...` commands."""
    out = {"merge": None, "deploy": None, "cleanup": None}
    for cmd in CMD.findall(reason or ""):
        if "gh pr merge" in cmd:
            out["merge"] = cmd
        elif "selector_check.py deploy" in cmd:
            out["deploy"] = cmd
        elif "merge-cleanup" in cmd:
            out["cleanup"] = cmd
    return out


STEPS = (
    "choose",
    "build",
    "PR checks",
    "seam",
    "live gate",
    "merge",
    "deploy",
    "cleanup",
)
QUIET_SECONDS = 30 * 60
STARTING_SECONDS = 5 * 60
STEP_LINE = re.compile(
    r"^(step|worker): (" + "|".join(STEPS) + r"|working|idle|blocked|PR up)\b"
    r"(?: (\S+))?(?:  until (\S+) \((.+)\))?\s*$"
)
WAITS = {
    "choose": "the chooser to pick a bundle",
    "build": "the worker to build",
    "PR checks": "the PR's checks",
    "seam": "the seam run",
    "live gate": "the live gate",
    "merge": "the merge",
    "deploy": "the deploy",
    "cleanup": "the cleanup",
}
WORKER_WAITS = {
    "working": "the worker, which is working",
    "idle": "the worker, which is idle",
    "blocked": "the worker, which is blocked",
    "PR up": "the worker's PR, which is up",
}


def local_time(stamp):
    return time.strftime("%H:%M", time.localtime(epoch(stamp)))


def progress_wait(progress, now):
    """Where a running drain is and what it waits for, from its `step:` and `worker:` lines
    (drain/CONTRACT.md § Progress lines): `{step, sentence, until, stalled}`. Stalled: the
    deadline the latest line stated has passed, or, for a latest line with no deadline, no line
    for 30 minutes; a stated future deadline makes quiet a healthy wait. Before its first step
    line a drain has `step` None (`no_step_wait`); with no progress line at all, None."""
    step, latest = None, None
    for _, text in progress:
        m = STEP_LINE.match(text)
        if not m:
            continue
        kind, name = m.group(1), m.group(2)
        if kind == "step":
            step, latest = name, m
        elif step is not None:
            latest = m
    if step is None:
        return no_step_wait(progress, now)
    name = latest.group(2)
    what = WAITS[name] if latest.group(1) == "step" else WORKER_WAITS[name]
    until, limit = latest.group(4), latest.group(5)
    sentence = f"Waiting on {what}"
    sentence += (
        f" until {local_time(until)} ({limit})." if until else ", with no deadline."
    )
    last = epoch(progress[-1][0])
    overdue = until is not None and epoch(until) < now
    quiet = until is None and now - last >= QUIET_SECONDS
    stalled = overdue or quiet
    if stalled:
        sentence += " Overdue." if overdue else " Nothing written for 30 minutes."
    return {"step": step, "sentence": sentence, "until": until, "stalled": stalled}


# A drain that is or may be live, or waits in the queue.
LIVE = ("running", "stalled", "unknown", "queued")


def row_view(drain, queued, triage):
    """What a row shows, decided here: `status` (running, stalled, failed, queued, finished,
    idle, or unknown when job-run did not answer), the step, the why-sentence, the bundle
    in flight, its start and the last line's time, the done bundles, whether it is `live`
    (`LIVE`: no Drain button), and the buttons that apply. Triage hides only on a count of 0:
    `triage` is None while the count is unread, and the button stays."""
    drain = drain or {}
    state = drain.get("state")
    wait = drain.get("wait")
    if state == "unknown":
        status = "unknown"
    elif state == "running":
        status = "stalled" if wait and wait["stalled"] else "running"
    elif queued:
        status = "queued"
    else:
        status = state or "idle"
    return {
        "status": status,
        "live": status in LIVE,
        "step": wait["step"] if wait else None,
        "why": wait["sentence"] if wait else None,
        "bundle": drain.get("bundle"),
        "started": drain.get("started"),
        "last_line": drain.get("last_line"),
        "done": drain.get("done_bundles", []),
        "actions": {
            "drain": status not in LIVE,
            "triage": triage is None or triage["total"] > 0,
        },
    }


def no_step_wait(progress, now):
    """The wait of a drain with no `step:` line yet: it is starting, or it started before the
    board could follow it (or a spec bundle, which writes no `step: choose`, is waiting on its
    run slot). Never stalled, and no step for the strip; after the first minutes the sentence
    names the open bundle and its start and quotes the latest line, which says what it is doing."""
    if not progress:
        return None
    first = progress[0][0]
    if now - epoch(first) < STARTING_SECONDS:
        sentence = "Starting: no step line yet."
    else:
        bundle, began, _ = outcomes(progress)
        sentence = "No step lines: this drain started before the board could follow it"
        if bundle:
            sentence += (
                f"; its bundle is {bundle['title']}, started {local_time(began)}"
            )
        sentence += f". Latest line: {progress[-1][1]}"
    return {"step": None, "sentence": sentence, "until": None, "stalled": False}


def failed(job):
    info = job["exit"] or {}
    if job["status"] == "killed" or info.get("cause") == "killed":
        return True
    if info and info.get("rc") not in (None, "0"):
        return True
    return any(t.startswith(("stopped:", "drain.py:")) for _, t in job["progress"])


def drain_view(job, now):
    """One drain, as `row_view` reads it, and its Needs-you cards. A drain with no exit file whose
    `job-run --status` could not be read is `unknown`, never finished: it may be running,
    so it keeps its bundle and wait and Drain all leaves it alone."""
    progress = job["progress"]
    open_bundle, began, ended = outcomes(progress)
    stamp = ended_at(job)
    age_days = None if stamp is None else int((now - stamp) // 86400)
    maybe_live = job["status"] in ("alive", "unknown")
    recent = maybe_live or (age_days is not None and age_days < WINDOW_DAYS)
    cards = []
    if recent:
        for t, o, at in ended:
            if o.startswith("handed to Chris"):
                reason = o.split(":", 1)[1].strip()
                cards.append(card(job, "handed", t, reason, at=epoch(at)))
        if failed(job):
            stopped = next(
                (
                    (at, x)
                    for at, x in reversed(progress)
                    if x.startswith(("stopped:", "drain.py:"))
                ),
                None,
            )
            reason = (
                stopped[1]
                if stopped
                else f"the run ended {(job['exit'] or {}).get('cause') or job['status']}"
            )
            cards.append(card(job, "failed", [], reason, progress, ended_at(job)))
    if job["status"] == "alive":
        state = "running"
    elif job["status"] == "unknown":
        state = "unknown"
    elif not recent:
        state = "idle"
    elif failed(job):
        state = "failed"
    else:
        state = "finished"
    view = {
        "state": state,
        "bundle": open_bundle if maybe_live else None,
        "wait": progress_wait(progress, now) if maybe_live else None,
        # Times come from the progress file's own stamps, never the clock.
        "started": epoch(began) if maybe_live and began else None,
        "last_line": epoch(progress[-1][0]) if recent and progress else None,
        "done_bundles": done_bundles(progress) if recent else [],
    }
    return view, cards


MERGE_PR = re.compile(r"gh pr merge (\d+) --repo ([\w.-]+/[\w.-]+)")


def pr_of(reason, merge):
    """`{number, url}` of the pull request a hand-over names: the URL in its reason, else the
    one its merge line merges; None when it names none (handed over with no PR)."""
    found = PULL.search(reason or "")
    if found:
        return {"number": int(found.group(2)), "url": found.group(1)}
    m = MERGE_PR.search(merge or "")
    if m:
        return {
            "number": int(m.group(1)),
            "url": f"https://github.com/{m.group(2)}/pull/{m.group(1)}",
        }
    return None


def card_key(job_name, at, kind, ticket_list):
    """A Needs-you card's identity, stable across restarts: the job, the run's end time, the
    kind and the tickets. A newer run's cards have another key."""
    return "|".join([job_name, str(at), kind, ",".join(map(str, ticket_list))])


def closed(card_tickets, open_numbers):
    """Whether every ticket a card names is known closed. `open_numbers` is the repo's open
    issue numbers, or None when the answer is missing or cut: then the tickets count as
    open. A card naming no tickets is never closed."""
    return (
        open_numbers is not None
        and bool(card_tickets)
        and not set(card_tickets) & set(open_numbers)
    )


def card(job, kind, ticket_list, reason, progress=(), at=None):
    found = lines_of(reason)
    if (
        kind == "failed"
    ):  # a failed drain carries the lines of any bundle it handed over
        for _, text in progress:
            for k, v in lines_of(text).items():
                found[k] = found[k] or v
    return {
        "key": card_key(job["name"], at, kind, ticket_list),
        "kind": kind,
        "at": at,
        # A failed run names no PR of its own: its card carries the hand-over's lines, not its PR.
        "pr": pr_of(reason, found["merge"]) if kind == "handed" else None,
        "job": job["name"],
        "repo": job["repo"],
        "tickets": ticket_list,
        "reason": reason,
        **found,
        "links": links(
            reason, *(t for _, t in progress if kind == "failed" and "log kept at" in t)
        ),
    }


def drain_all_plan(rows):
    """The paths Drain all starts, most ready first (ties keep the table's order): repos
    with an unblocked ready ticket and no drain that is or may be live. An unread count is
    not ready."""
    eligible = [
        r
        for r in rows
        if (r["ready"] or 0) > 0
        and (r["drain"] or {}).get("state") not in ("running", "unknown")
    ]
    return [r["path"] for r in sorted(eligible, key=lambda r: -r["ready"])]


def day_of(seconds):
    """The local calendar day of an epoch: `(year, month, day)`."""
    t = time.localtime(seconds)
    return (t.tm_year, t.tm_mon, t.tm_mday)


def rank_of(status, needs):
    """Default order: what needs Chris or may be stuck (needs-you, stalled, unknown, failed)
    first, then running, then queued, then the rest."""
    if needs or status in ("stalled", "unknown", "failed"):
        return 0
    return {"running": 1, "queued": 2}.get(status, 3)


def summary_of(rows, now, memory, cores=None):
    """The line under the title: how many rows are in each state, the bundles merged on the
    local day of `now`, the memory figure (`{used, total}` in MiB) and the cores figure
    (`{used, total}`, load over cores), each None when unread."""
    states = [r["view"]["status"] for r in rows]
    merged = sum(r["view"]["merged_today"] for r in rows)
    return {
        "running": states.count("running"),
        "queued": states.count("queued"),
        "stalled": states.count("stalled"),
        "unknown": states.count("unknown"),
        "merged_today": merged,
        "memory": memory,
        "cores": cores,
    }


def build(
    repos,
    jobs,
    counts,
    now,
    queue=(),
    memory=None,
    merges=None,
    dismissed=frozenset(),
    cores=None,
):
    """`{rows, needs_you, summary}`. A row per repo of `repos` (`[(name, path)]`), then one per drain
    whose repo is not listed. `counts` maps a repo path to its counts or None; `queue` is the
    repo paths Drain all left waiting for memory, and a row's `queued` is its place in it
    (1 first) or None. `memory` is the figure the summary shows; `merges` the merged
    bundles per repo (`merges_of` the jobs when not given, which forgets an earlier run whose
    progress a restart emptied). A card is dropped when its key is in `dismissed`, or when
    every ticket it names is closed (`closed`). A row's `drain` is its `{state}`, which Drain
    all plans from, or None; all the page draws is in its `view`, which also says whether it
    is `idle` (folds into the footer) and its default-order `rank`."""
    by_repo = {}
    for job in jobs:  # the newest run per repo wins
        old = by_repo.get(job["repo"])
        if old is None or (ended_at(job) or 0) >= (ended_at(old) or 0):
            by_repo[job["repo"]] = job
    listed = {path for _, path in repos}
    entries = [(n, p, True) for n, p in repos] + [
        (p.rstrip("/").rsplit("/", 1)[-1] or p, p, False)
        for p in by_repo
        if p not in listed
    ]
    queue = list(queue)
    rows, cards = [], []
    for name, path, active in entries:
        job = by_repo.get(path)
        view, job_cards = drain_view(job, now) if job else (None, [])
        c = counts.get(path)
        queued = queue.index(path) + 1 if path in queue else None
        shown = row_view(view, queued, c["triage"] if c else None)
        rows.append(
            {
                "name": name,
                "path": path,
                "listed": active,
                "ready": c["ready"] if c else None,
                "human": c["human"] if c else None,
                "triage": c["triage"] if c else None,
                "drain": view and {"state": view["state"]},
                "queued": queued,
                "view": shown,
            }
        )
        open_numbers = c.get("open") if c else None
        cards += [
            {**x, "repo_name": name}
            for x in job_cards
            if x["key"] not in dismissed and not closed(x["tickets"], open_numbers)
        ]
    needing = {c["repo"] for c in cards}
    today = day_of(now)
    merges = merges_of(jobs) if merges is None else merges
    for r in rows:
        v, t = r["view"], r["triage"]
        v["needs_you"] = r["path"] in needing
        v["merged_today"] = sum(
            day_of(at) == today for at, _ in merges.get(r["path"], ())
        )
        v["rank"] = rank_of(v["status"], v["needs_you"])
        # Idle: no drain, nothing for Chris, and every count read as zero: an unread count
        # is not idle.
        v["idle"] = (
            v["status"] == "idle"
            and not v["needs_you"]
            and r["ready"] == 0
            and r["human"] == 0
            and t is not None
            and t["total"] == 0
        )
    return {
        "rows": rows,
        "needs_you": cards,
        "summary": summary_of(rows, now, memory, cores),
    }
