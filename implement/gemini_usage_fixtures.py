"""Gemini usage fixtures shared by the tests of the usage gate, the status-line helper, the
Gemini pass, the audit and fresh-eyes: an `agy -p /usage` bucket and reply, the cache file the
helper keeps, and `install_agy`, the one installer of the one stub `agy` (`fake_agy.py`).
Not a suite: `tests/all.sh` discovers only `*_test.py`."""

import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

DAY = 86400
CACHE_REL = Path(".cache") / "agent-skills" / "gemini-usage.json"
SWITCH_REL = Path(".config") / "agent-skills" / "gemini-reviews-off"
# What `agy` reports for the reset of a window it has no reading for.
EPOCH_ZERO = "1970-01-01T00:00:00Z"

FAKE_AGY = Path(__file__).with_name("fake_agy.py")


def install_agy(bindir):
    """`fake_agy.py` as `<bindir>/agy`, run by this interpreter whatever PATH holds."""
    agy = Path(bindir) / "agy"
    agy.write_text(f"#!{sys.executable}\n" + FAKE_AGY.read_text())
    agy.chmod(0o755)
    return agy


DENY_RULES = ["command(*)", "write_file(*)", "mcp(*)", "read_url(*)", "execute_url(*)"]
SETTINGS_REL = ".gemini/antigravity-cli/settings.json"


def write_agy_settings(home, deny=DENY_RULES, raw=None):
    """`<home>/.gemini/antigravity-cli/settings.json` holding `deny` (or the text `raw`)."""
    path = Path(home) / SETTINGS_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        raw if raw is not None else json.dumps({"permissions": {"deny": deny}})
    )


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


def token_path(home):
    """Where a logged-in `agy` keeps its token under `home`: `agy_session.TOKEN`, the one place
    the name is written."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
    import agy_session

    return Path(home) / agy_session.TOKEN


def write_agy_token(home, refresh="refresh-token"):
    """The token file as a logged-in `agy` keeps it (a `token.refresh_token`): the check every
    launch goes through (`common/agy_session.py`)."""
    path = token_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"token": {"refresh_token": refresh}}))
