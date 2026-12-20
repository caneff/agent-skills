"""GitHub's rate limit as the drain board reads it."""

import subprocess
import time


def rate_limit_reset():
    """The epoch second GitHub's rate limit lifts, from the headers of `gh api -i user`
    (`Retry-After` of a secondary limit, else `X-Ratelimit-Reset`), else None: also when gh
    could not run or the call succeeded, which proves no limit lifted (a secondary or
    GraphQL limit can refuse a drain while this REST call passes). Not `gh api
    rate_limit`: that endpoint reported budget left while calls were refused (2026-12-20)."""
    try:
        done = subprocess.run(
            ["gh", "api", "-i", "user"], capture_output=True, text=True, timeout=30
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode == 0:
        return None
    headers = {}
    for line in done.stdout.splitlines():
        name, sep, value = line.partition(":")
        if sep:
            headers[name.strip().lower()] = value.strip()
    if headers.get("retry-after", "").isdigit():
        return time.time() + float(headers["retry-after"])
    if headers.get("x-ratelimit-reset", "").isdigit():
        return float(headers["x-ratelimit-reset"])
    return None
