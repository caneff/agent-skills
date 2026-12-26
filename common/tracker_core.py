"""What `tracker.GhTracker` and `tracker_memory.MemoryTracker` share: the errors, the label reads
and `/file-ticket`'s `Blocked by` contract. Import a name defined here from here, never through
`tracker` (`tests/tracker_names_test.py`)."""

import importlib
import re
import sys
from pathlib import Path

CLAIMED_LABEL = "in-progress"


# A read that cannot connect to GitHub is asked again for this long, `CONNECT_PAUSE` apart.
CONNECT_SECONDS = 5 * 60
CONNECT_PAUSE = 15
_CONNECTION_LOST = re.compile(
    r"error connecting to|dial tcp|no such host|connection (?:reset|refused)|i/o timeout"
    r"|timed out|TLS handshake timeout|network is unreachable|context deadline exceeded",
    re.IGNORECASE,
)
_WRITE_FLAGS = {"-X", "--method", "-f", "-F", "--field", "--raw-field", "--input"}


def _writes(arg):
    """Whether one `gh api` argument is a write flag, spelled `--method POST`, `--method=POST`
    or `-XPOST`."""
    return arg.split("=")[0] in _WRITE_FLAGS or (
        arg[:2] in ("-X", "-f", "-F") and not arg.startswith("--")
    )


def connection_lost(exc):
    """Whether `exc` (a `TrackerError`) says `gh` could not reach GitHub."""
    return bool(_CONNECTION_LOST.search(str(exc)))


def is_read(args):
    """Whether `gh <args>` only reads: `api` with no write flag, `search`, or `view`/`list`. Only a
    read is repeated by `gh_text`; `pr_settle.gh_merger` repeats the one write, a merge, and only
    after a read shows it did not land."""
    if not args:
        return False
    if args[0] == "api":
        return not any(_writes(a) for a in args)
    return args[0] == "search" or args[1:2] in (["view"], ["list"])


class TrackerError(Exception):
    """The tracker could not answer; str() says why in one line."""


class BlockedByEdgeError(Exception):
    """The ticket was filed (`url`) but a native blocked-by edge was not: `failed` maps each blocker
    as written to why. Not a `TrackerError`: a caller catching that as "not filed" would drop the
    URL and file a duplicate."""

    def __init__(self, url, failed):
        self.url, self.failed = url, failed
        super().__init__(
            f"{url} filed, but the blocked-by edge failed for "
            + "; ".join(f"{b}: {why}" for b, why in failed.items())
        )


def is_foreign_blocker(blocker):
    """Whether a blocker from `native_blockers` is `owner/repo#N` (another repo), not a bare
    number."""
    return isinstance(blocker, str) and bool(
        re.fullmatch(r"[\w.-]+/[\w.-]+#\d+", blocker)
    )


def open_blockers(edges):
    """The open ones of a tracker's `native_edges` answer."""
    return [blocker for blocker, state in edges.items() if state == "open"]


def blocker_name(blocker):
    """A native blocker as written to a reader: `#7`, or `owner/repo#3` for a foreign one."""
    return blocker if is_foreign_blocker(blocker) else f"#{blocker}"


NONE_BLOCKERS = "- None \u2014 can start immediately."


def _blocker_ref(blocker, repo=None):
    if isinstance(blocker, int) and not isinstance(blocker, bool):
        return f"#{blocker}"
    ref = blocker.strip() if isinstance(blocker, str) else ""
    if re.fullmatch(r"#?\d+", ref):
        return "#" + ref.lstrip("#")
    if re.fullmatch(r"[\w.-]+/[\w.-]+#\d+", ref):
        slug, number = ref.split("#")
        return f"#{number}" if slug == repo else ref
    raise TrackerError(f"blocker {blocker!r} is neither a number nor owner/repo#number")


def blocker_refs(blockers, repo=None):
    """`blockers` (a list) as `_blocker_ref` writes them; a bare string is refused, not split."""
    if isinstance(blockers, (str, bytes)):
        raise TrackerError("blockers must be a list of numbers or owner/repo#number")
    return [_blocker_ref(b, repo) for b in blockers]


def _declares_blocked_by(body):
    """Whether `body` already declares its blockers as the frontier reader
    (`implement-spec/frontier.py`) reads it; a second declaration counts too."""
    path = str(Path(__file__).resolve().parent / ".." / "implement-spec")
    if path not in sys.path:
        sys.path.insert(0, path)
    return importlib.import_module("frontier").blocked_by_section(body) is not None


def with_blocked_by(body, blockers=(), repo=None):
    """`body` ending in a `## Blocked by` section (`/file-ticket`'s contract). A body that already
    declares one is returned unchanged; passing `blockers` too is refused, since the two could
    disagree. A section the frontier reader cannot read back is refused, never filed as "no
    blockers"."""
    refs = blocker_refs(blockers, repo)
    if _declares_blocked_by(body):
        if refs:
            raise TrackerError(
                "the body already declares a `Blocked by`: pass blockers or declare "
                "them in the body, not both"
            )
        return body
    items = "\n".join(f"- {r}" for r in refs) or NONE_BLOCKERS
    filed = body.rstrip("\n") + "\n\n## Blocked by\n\n" + items + "\n"
    if not _declares_blocked_by(filed):
        raise TrackerError(
            "the appended `Blocked by` section is not readable (the body ends inside "
            "an unclosed code fence?); nothing filed"
        )
    return filed


def edge_target(ref):
    """What `gh issue edit --add-blocked-by` takes for `ref`: the number, or the URL cross-repo."""
    if ref.startswith("#"):
        return ref[1:]
    slug, number = ref.split("#")
    return f"https://github.com/{slug}/issues/{number}"


def add_edges(url, refs, add_one):
    """Call `add_one(number, ref)` per blocker ref of the issue at `url`; every failure is
    collected and raised together as a `BlockedByEdgeError`."""
    match = re.search(r"/issues/(\d+)\s*$", url.splitlines()[-1])
    failed = {}
    for ref in refs:
        try:
            if not match:
                raise TrackerError(f"no issue number in {url!r}")
            add_one(int(match.group(1)), ref)
        except TrackerError as exc:
            failed[ref] = str(exc)
    if failed:
        raise BlockedByEdgeError(url, failed)


def read_text(path):
    """The UTF-8 text of the file at `path`; a file that cannot be read raises `TrackerError`."""
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise TrackerError(f"cannot read {path}: {exc}") from None


def labels(issue):
    """The set of label names on a REST or `gh issue view` issue. A missing or malformed
    `labels` field raises: it is not an issue with no labels."""
    listed = issue.get("labels") if isinstance(issue, dict) else None
    if not isinstance(listed, list) or not all(
        isinstance(x, dict) and "name" in x for x in listed
    ):
        raise TrackerError(
            f"issue #{issue.get('number') if isinstance(issue, dict) else '?'} does not say its labels"
        )
    return {x["name"] for x in listed}
