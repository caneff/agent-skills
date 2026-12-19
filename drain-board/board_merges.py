"""The merged bundles of the last two days, kept in `merges.json` beside the saved counts.
`job-run` empties a drain's progress file each time that drain starts, so a repo's second
drain of a day would otherwise take the first one's merges out of "merged today"."""

import json
import threading

import board_sources
import board_state

KEEP_SECONDS = 2 * 86400
LOCK = threading.Lock()


def merges_file():
    return board_sources.counts_file().with_name("merges.json")


def load():
    """`{repo path: {(epoch, tickets)}}`; a file that is missing or does not read as that
    is empty, and the progress files still give their own merges."""
    try:
        raw = json.loads(merges_file().read_text())
        return {
            repo: {(int(at), tuple(map(int, nums))) for at, nums in entries}
            for repo, entries in raw.items()
        }
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def remember(jobs, now):
    """The merged bundles per repo: those in `jobs`' progress and those seen before, the
    ones older than `KEEP_SECONDS` dropped. Written back only when that changed; a failed
    write is not an error, as with the saved counts."""
    with LOCK:
        saved = load()
        merged = board_state.merges_of(jobs)
        out = {}
        for repo in saved.keys() | merged.keys():
            kept = {
                m
                for m in saved.get(repo, set()) | merged.get(repo, set())
                if now - m[0] < KEEP_SECONDS
            }
            if kept:
                out[repo] = kept
        if out != saved:
            target = merges_file()
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                scratch = target.with_name(target.name + ".tmp")
                scratch.write_text(json.dumps({r: sorted(m) for r, m in out.items()}))
                scratch.replace(target)
            except OSError:
                pass
        return out
