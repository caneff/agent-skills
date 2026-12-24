"""The `suggest` mode: the owned repos worth sweeping."""

import datetime as _dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent / "harness"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import owners
import shellcmd
import tracker
import tracker_core
from records import _abspath, _probe

SUGGEST_DAYS = 14


DEFAULT_ROOTS = (
    "~/src,~/.agents"  # agent-skills lives at ~/.agents/skills, as `landed` scans it
)


SEARCH_LIMIT = 1000  # `gh search` returns at most 1000 results


def recent_pr_repos():
    """Sorted `owner/name`s of owned repos where the user authored a PR in the
    last `SUGGEST_DAYS` days. Raises RuntimeError on any `gh` failure, on an
    unreadable owner list (only the list decides, no login), and on a
    reply that hit the result limit: an empty or short list must mean "no
    more PRs", never "the search broke" or "the search was cut off"."""
    since = (_dt.datetime.now(_dt.UTC) - _dt.timedelta(days=SUGGEST_DAYS)).strftime(
        "%Y-%m-%d"
    )
    try:
        rows = tracker.GhTracker().search_prs(since, SEARCH_LIMIT)
    except tracker_core.TrackerError as e:
        raise RuntimeError(f"gh search prs failed: {e}") from e
    try:
        names = {pr["repository"]["nameWithOwner"] for pr in rows}
    except (KeyError, TypeError) as e:
        raise RuntimeError(
            f"gh search prs reply unreadable ({type(e).__name__}: {e})"
        ) from e
    if len(rows) >= SEARCH_LIMIT:
        raise RuntimeError(
            f"gh search prs returned {len(rows)} PRs, its limit: the list may be cut off"
        )
    try:
        return sorted(n for n in names if owners.is_owned(n.split("/", 1)[0], ""))
    except owners.OwnersError as e:
        raise RuntimeError(f"owner list unreadable ({e})") from e


def local_checkouts(roots):
    """Map `owner/name` -> one checkout path, from the git checkouts directly
    under each root. Of several checkouts of one repo, a primary checkout (a
    `.git` directory) beats a worktree, then the shorter, then the earlier
    path: either serves, since the sweep comes from `origin`."""
    found = {}
    for root in roots:
        root = _abspath(Path(root).expanduser())
        for entry in (
            sorted(c.name for c in Path(root).iterdir())
            if _probe(Path.is_dir, root)
            else []
        ):
            path = str(Path(root, entry))
            if not _probe(Path.exists, Path(path, ".git")):
                continue
            try:
                slug = shellcmd.origin_slug(path)
            except shellcmd.CmdError as e:
                # origin_slug raises on a checkout with no origin remote, which has no slug to
                # sweep under, and on a git that could not answer; either way it is skipped, and
                # named, so a failed read is never silently taken for "no origin".
                print(f"skipped checkout {path}: {e}", file=sys.stderr)
                continue
            if slug:
                key = (not _probe(Path.is_dir, Path(path, ".git")), len(path), path)
                found.setdefault(slug, []).append((key, path))
    return {slug: min(c)[1] for slug, c in found.items()}


def suggest_mode(roots):
    """Print `suggest: <path>` per repo worth sweeping, `skipped: <repo> (no
    local checkout)` per repo that has recent PRs but no checkout."""
    try:
        recent = recent_pr_repos()
    except RuntimeError as e:
        sys.exit(f"driver.py suggest: {e}")
    if not recent:
        print(f"no owned repo has a PR in the last {SUGGEST_DAYS} days")
        return
    checkouts = local_checkouts(roots)
    for slug in recent:
        if slug in checkouts:
            print(f"suggest: {checkouts[slug]}")
        else:
            print(f"skipped: {slug} (no local checkout)")
