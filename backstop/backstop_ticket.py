"""A red night's ticket. `file_red` is the whole filing: the open tickets that
already name a suite, the merges since the last green sha, their selector
verdicts, the body, the filing and the verdict record."""

import collections
import datetime
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
from backstop_core import BackstopError, asked, git, verdicts_path
from scratch_run import one_line

_MARKER = re.compile(r"<!-- backstop suites: (.*?) -->")


def open_backstop_tickets(ctx):
    """`{suite: ticket number}` over the open `bug` tickets carrying the
    marker. A marker that does not parse names nothing, so its suites are
    filed again: a duplicate ticket, never a failure left unfiled."""
    named = {}
    for issue in asked(ctx.tracker.issues, "bug"):
        if "pull_request" in issue:  # the REST issue list holds pull requests too
            continue
        m = _MARKER.search(issue.get("body") or "")
        try:
            suites = json.loads(m.group(1)) if m else []
        except ValueError:
            suites = []
        for suite in suites if isinstance(suites, list) else []:
            named.setdefault(suite, issue["number"])
    return named


_PR = re.compile(r"\(#(\d+)\)\s*$")

# The first-parent commits since the last green sha, as `<sha> <subject>`
# lines: `merges` name a PR, `direct` do not; `why` they could not be listed.
Since = collections.namedtuple("Since", "merges direct why")


def commits_since(ctx, last, tip):
    if not last:
        return Since(
            [], [], "no green run on record, so the merges since one cannot be listed"
        )
    try:
        listed = git(
            ["log", "--first-parent", "--reverse", "--format=%H %s", f"{last}..{tip}"],
            cwd=ctx.root,
        )
    except BackstopError as exc:
        return Since(
            [], [], f"the merges since {last} could not be listed: {one_line(exc, 150)}"
        )
    lines = listed.splitlines()
    return Since(
        [x for x in lines if _PR.search(x)],
        [x for x in lines if not _PR.search(x)],
        None,
    )


def last_selector(ctx, number):
    """`(body, None)`, the PR's last `selector:` comment ("" when it has none),
    or `(None, why)` when its comments cannot be read."""
    try:
        bodies = asked(ctx.tracker.pr_comments, int(number))
    except BackstopError as exc:
        return None, f"#{number}'s comments could not be read ({one_line(exc, 100)})"
    return next((b for b in reversed(bodies) if b.startswith("selector:")), ""), None


def listing_of(number, body):
    """`(suites, None)` from a `selector:` comment, or `(None, why)` when it
    has no readable listing."""
    fence = re.search(r"\n```\n(.*?)\n?```", body, re.S)
    if not body.startswith("selector: listed ") or not fence:
        return None, f"#{number} has no `selector:` listing"
    return {x.strip() for x in fence.group(1).splitlines() if x.strip()}, None


def pr_listing(ctx, number):
    """`listing_of` the PR's last `selector:` comment."""
    body, why = last_selector(ctx, number)
    return (None, why) if why else listing_of(number, body)


# The comment's `cache:` section, as `implement/seam_listing.py` writes it.
_REUSED = re.compile(r"^cache: reused \d+ suites?\n\n```\n(.*?)\n```$", re.M | re.S)
_UNCHECKED = re.compile(r"^cache: not checked: ", re.M)


def merge_comments(ctx, since):
    """`{number: last_selector(...)}` over the PR merges in `since`."""
    numbers = [_PR.search(line).group(1) for line in since.merges]
    return {n: last_selector(ctx, n) for n in numbers}


def address_of(suite):
    """The Pants address of a suite command: its last word as
    `<directory>:<file>`, the cache allowlist's line."""
    directory, slash, name = (suite.split() or [""])[-1].rpartition("/")
    return f"{directory if slash else '//'}:{name}"


def cache_misses(comments, failed):
    """`{suite: (address, "#7, #8")}` for the failing suites a merge's
    `cache:` listing names, by the suite's command or its address."""
    reused = {}
    for number, (body, _) in comments.items():
        found = _REUSED.search(body or "")
        for line in found.group(1).splitlines() if found else []:
            reused.setdefault(line.strip(), []).append(f"#{number}")
    out = {}
    for suite in failed:
        for name in (address_of(suite), suite):
            if name in reused:
                out[suite] = (name, ", ".join(reused[name]))
                break
    return out


def reuse_unchecked(comments):
    """The merges whose reuse could not be read: no tag there says nothing."""
    return [
        f"#{n}" for n, (body, why) in comments.items() if why or _UNCHECKED.search(body)
    ]


def verdicts(ctx, last, since, failed, comments):
    """`{suite: (verdict, detail)}` over the PR merges in `since`; its direct
    commits owe no listing."""
    if since.why or not since.merges:
        why = since.why or f"no PR merge landed since the last green sha {last}"
        return dict.fromkeys(failed, ("unknown", why))
    listings, gaps = {}, []
    for number, (body, why) in comments.items():
        suites, gap = (None, why) if why else listing_of(number, body)
        if gap:
            gaps.append(gap)
        else:
            listings[f"#{number}"] = suites
    out = {}
    for suite in failed:
        hits = [n for n, suites in listings.items() if suite in suites]
        if hits:
            out[suite] = ("hit", f"selected by {', '.join(hits)}")
        elif gaps:
            readable = (
                f" (none of {', '.join(listings)} selected it)" if listings else ""
            )
            out[suite] = ("unknown", "; ".join(gaps) + readable)
        else:
            out[suite] = ("miss", f"selected by none of {', '.join(listings)}")
    return out


def record_verdicts(ctx, tip, judged, suites, cached):
    """Append the filed suites' verdicts; the running `miss` count."""
    path = verdicts_path(ctx)
    with path.open("a") as f:
        for s in suites:
            row = {
                "sha": tip,
                "suite": s,
                "verdict": judged[s][0],
                "date": datetime.date.today().isoformat(),
            }
            if s in cached:
                row["cache_miss"] = True
            f.write(json.dumps(row) + "\n")
    with path.open() as f:
        return sum(json.loads(x).get("verdict") == "miss" for x in f if x.strip())


def suite_line(suite, judged, cached):
    line = f"- `{suite}`: {judged[suite][0]}, {judged[suite][1]}"
    if suite in cached:
        address, merges = cached[suite]
        line += (
            f"; **cache miss**, reused by {merges}: drop `{address}` from the "
            "cache allowlist (`tests/cacheable.txt`)"
        )
    return line


def ticket_body(ctx, tip, last, failed, judged, ref, since, cached=(), unread=()):
    lines = [
        f"The nightly backstop read the full seam of `{ctx.repo}` on `{ctx.default}` at {tip} and it went red.",
        "",
        "## Failing suites",
        "",
        "Each with its selector verdict: `hit` when a merge below selected it, `miss` when every merge has a "
        "listing and none did, `unknown` when a merge's listing is missing. `cache miss` is added when a merge "
        "below reused the suite's cached result.",
        "",
    ]
    lines += [suite_line(s, judged, dict(cached)) for s in failed]
    if unread:
        lines += [
            "",
            f"Cache reuse not checked for {', '.join(unread)}: a suite one of them reused is not tagged.",
        ]
    lines += [
        "",
        f"## Merges since the last green sha ({last or 'none on record'})",
        "",
    ]
    lines += [f"- {x}" for x in since.merges] or [
        f"- ({since.why or 'none that names a PR'})"
    ]
    if since.direct:
        lines += [
            "",
            "## Direct commits since the last green sha",
            "",
            "Commits naming no PR: the non-code lane, which runs no narrowed command and owes no listing.",
            "",
        ]
        lines += [f"- {x}" for x in since.direct]
    lines += [
        "",
        "## Log",
        "",
        f"{ref}.",
        "",
        f"<!-- backstop suites: {json.dumps(failed)} -->",
        "",
    ]
    return "\n".join(lines)


def file_ticket(ctx, tip, failed, body):
    """The new ticket's URL."""
    title = (
        f"backstop: full seam red on {ctx.default.split('/')[-1]}: {', '.join(failed)}"
    )
    return asked(
        ctx.tracker.create_issue, one_line(title, 200), body, ["bug", "ready-for-agent"]
    )


def file_red(ctx, red, last):
    """File a ticket for the red `Night`'s suites that no open one names, or
    name the tickets that do; the notification's body. `last` is the last
    green sha, or None. A filing that could not be made raises `BackstopError`
    carrying the body that says so; a verdict record that could not be written
    is said on stderr and in the body."""
    tip, failed = red.sha, red.detail
    failing = f"{', '.join(failed)} failing at {tip[:12]}"
    try:
        return _file_or_name(ctx, red, last, failing)
    except (BackstopError, ValueError, OSError) as exc:
        raise BackstopError(
            f"{failing}; no ticket filed: {one_line(exc, 200)}"
        ) from exc


def _file_or_name(ctx, red, last, failing):
    tip, failed = red.sha, red.detail
    named = open_backstop_tickets(ctx)
    new = [s for s in failed if s not in named]
    if not new:
        held = sorted({named[s] for s in failed})
        return f"still red: {', '.join(failed)} at {tip[:12]}, open in " + ", ".join(
            f"#{n}" for n in held
        )
    since = commits_since(ctx, last, tip)
    comments = merge_comments(ctx, since)
    judged = verdicts(ctx, last, since, failed, comments)
    cached = cache_misses(comments, failed)
    text = ticket_body(
        ctx,
        tip,
        last,
        failed,
        judged,
        red.ref,
        since,
        cached,
        reuse_unchecked(comments),
    )
    url = file_ticket(ctx, tip, failed, text)
    body = f"{failing}; filed {url}"
    try:
        misses = record_verdicts(ctx, tip, judged, new, cached)
    except (OSError, ValueError) as exc:
        print(
            f"backstop.py: selector verdicts not recorded: {one_line(exc, 200)}",
            file=sys.stderr,
        )
        return body + "; selector verdicts not recorded"
    return body + f"; {misses} selector {'miss' if misses == 1 else 'misses'} on record"
