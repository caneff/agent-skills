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
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "implement"))
from backstop_core import BackstopError, asked, git, verdicts_path
from scratch_run import one_line
from seam_listing import reuse_in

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
_NOT_A_PR = object()  # `last_selector`'s answer for a number that names no PR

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
    or `(None, why)` when its comments cannot be read, or `_NOT_A_PR` when
    GitHub says so: a subject may end in an issue's number."""
    try:
        bodies = asked(ctx.tracker.pr_comments, int(number))
    except BackstopError as exc:
        if f"Could not resolve to a PullRequest with the number of {number}." in str(
            exc
        ):
            return _NOT_A_PR
        return None, f"#{number}'s comments could not be read ({one_line(exc, 100)})"
    return next((b for b in reversed(bodies) if b.startswith("selector:")), ""), None


def listing_of(number, body):
    """`(suites, None)` from a `selector:` comment, or `(None, why)` when it
    has no readable listing."""
    fence = re.search(r"\n```\n(.*?)\n?```", body, re.S)
    if not body.startswith("selector: listed ") or not fence:
        return None, f"#{number} has no `selector:` listing"
    return {x.strip() for x in fence.group(1).splitlines() if x.strip()}, None


def read_merges(ctx, since):
    """`(since, {number: last_selector(...)})` over the PR merges in `since`,
    the returned `since` holding as direct commits those whose number is no PR."""
    merges, direct, comments = [], list(since.direct), {}
    for line in since.merges:
        number = _PR.search(line).group(1)
        selector = last_selector(ctx, number)
        if selector is _NOT_A_PR:
            direct.append(line)
        else:
            merges.append(line)
            comments[number] = selector
    return since._replace(merges=merges, direct=direct), comments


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
        for name in reuse_in(body or "")[0]:
            reused.setdefault(name, []).append(f"#{number}")
    out = {}
    for suite in failed:
        for name in (address_of(suite), suite):
            if name in reused:
                out[suite] = (name, ", ".join(reused[name]))
                break
    return out


def reuse_unchecked(comments):
    """`#<n> (<why>)` per merge whose reuse is not known: no tag there says
    nothing. A merge with no `selector:` comment (its gating run was a repo's own
    scope) is one."""
    out = []
    for n, (body, why) in comments.items():
        why = why or (reuse_in(body)[1] if body else "no `selector:` comment")
        if why:
            out.append(f"#{n} ({why})")
    return out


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


def record_verdicts(ctx, tip, judged, suites, missed):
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
            if s in missed:
                row["cache_miss"] = True
            f.write(json.dumps(row) + "\n")
    with path.open() as f:
        return sum(json.loads(x).get("verdict") == "miss" for x in f if x.strip())


def suite_line(suite, judged, missed):
    line = f"- `{suite}`: {judged[suite][0]}, {judged[suite][1]}"
    if suite in missed:
        address, merges = missed[suite]
        line += (
            f"; **cache miss**, reused by {merges}: drop `{address}` from the "
            "cache allowlist (`tests/cacheable.txt`)"
        )
    return line


def ticket_body(ctx, tip, last, failed, judged, ref, since, comments=None):
    """The ticket's text; `comments` (`read_merges`) carries the merges' reuse."""
    comments = comments or {}
    missed, unread = cache_misses(comments, failed), reuse_unchecked(comments)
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
    lines += [suite_line(s, judged, missed) for s in failed]
    if unread:
        lines += [
            "",
            f"Cache reuse not checked for {', '.join(unread)}: no suite is tagged for "
            "what they may have reused.",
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
            "Commits naming no PR (an issue number is not one): the non-code lane, which runs no narrowed command and owes no listing.",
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
    since, comments = read_merges(ctx, since)
    judged = verdicts(ctx, last, since, failed, comments)
    text = ticket_body(ctx, tip, last, failed, judged, red.ref, since, comments)
    url = file_ticket(ctx, tip, failed, text)
    body = f"{failing}; filed {url}"
    try:
        missed = cache_misses(comments, failed)
        misses = record_verdicts(ctx, tip, judged, new, missed)
    except (OSError, ValueError) as exc:
        print(
            f"backstop.py: selector verdicts not recorded: {one_line(exc, 200)}",
            file=sys.stderr,
        )
        return body + "; selector verdicts not recorded"
    return body + f"; {misses} selector {'miss' if misses == 1 else 'misses'} on record"
