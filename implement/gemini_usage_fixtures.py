"""Gemini usage fixtures shared by the tests of the usage gate, the status-line helper and the
audit: an `agy -p /usage` bucket and reply, the cache file the helper keeps, and a fake `agy`.
Not a suite: `tests/all.sh` discovers only `*_test.py`."""

import sys
import time
from datetime import UTC, datetime
from pathlib import Path

DAY = 86400
CACHE_REL = Path(".cache") / "agent-skills" / "gemini-usage.json"
SWITCH_REL = Path(".config") / "agent-skills" / "gemini-reviews-off"
# What `agy` reports for the reset of a window it has no reading for.
EPOCH_ZERO = "1970-01-01T00:00:00Z"

# Answers `-p /usage --output-format json` with $FAKE_AGY, or fails when it is unset; any call
# leaves `agy-called` in $HOME behind.
FAKE_AGY = f"""#!{sys.executable}
import os, sys
open(os.path.join(os.environ["HOME"], "agy-called"), "a").write(" ".join(sys.argv[1:]) + "\\n")
if sys.argv[1:] != ["-p", "/usage", "--output-format", "json"] or not os.environ.get("FAKE_AGY"):
    sys.exit(1)
print(os.environ["FAKE_AGY"])
"""


def stamp(epoch):
    return datetime.fromtimestamp(int(epoch), UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def bucket(bucket_id, pct, resets=None):
    """One bucket with `pct` percent used, resetting at `resets` (epoch seconds, or a literal
    `reset_time` string)."""
    resets = time.time() + 3 * DAY if resets is None else resets
    return {
        "id": bucket_id,
        "remaining_fraction": (100 - pct) / 100,
        "reset_time": resets if isinstance(resets, str) else stamp(resets),
    }


def buckets(weekly=5, resets=None, five_hour=0, five_resets=None):
    return [
        bucket("gemini-weekly", weekly, resets),
        bucket(
            "gemini-5h",
            five_hour,
            time.time() + 3 * 3600 if five_resets is None else five_resets,
        ),
    ]


def reply(items):
    """The `--output-format json` reply of `agy -p /usage` holding `items` in its Gemini group,
    beside the other group as the real one reports it."""
    other = [
        {"id": "3p-weekly", "remaining_fraction": 1, "reset_time": EPOCH_ZERO},
        {"id": "3p-5h", "remaining_fraction": 1, "reset_time": EPOCH_ZERO},
    ]
    return {
        "status": "SUCCESS",
        "command": {
            "name": "usage",
            "data": {
                "groups": [
                    {"name": "Gemini Models", "buckets": items},
                    {"name": "Claude and GPT models", "buckets": other},
                ]
            },
        },
    }


def cache(weekly=5, fetched=None, items=None, **kw):
    """The cache file's content: a reading of `weekly` percent (or of `items`) taken at `fetched`."""
    items = buckets(weekly, **kw) if items is None else items
    return {
        "fetchedAt": time.time() if fetched is None else fetched,
        "buckets": {b["id"]: b for b in items},
    }
