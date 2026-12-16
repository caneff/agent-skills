"""The drain board's control endpoints. A POST is accepted only from the board's own
page: it carries the token the server put into the page at start, and its `Origin` is the
board's own address. Either failing refuses the request before anything starts."""

import hmac
import json
import subprocess
import tempfile
from pathlib import Path

import board_sources

ADMISSION_SECONDS = 3  # how long job-run gets to refuse before the start counts as made
TOKEN_HEADER = "X-Board-Token"


def refusal(headers, port, token):
    """Why a POST must not run, or None when it came from the board's own page."""
    if headers.get("Origin") not in (
        f"http://127.0.0.1:{port}",
        f"http://localhost:{port}",
    ):
        return "foreign Origin"
    if not hmac.compare_digest(headers.get(TOKEN_HEADER) or "", token):
        return "missing or wrong token"
    return None


def drain_command(repo):
    """The job-run line that starts a drain on `repo`: named for the checkout directory."""
    repo = str(repo)
    return [
        "job-run",
        "--name",
        f"drain-{Path(repo).name}",
        "--timeout",
        "0",
        "--memory",
        "8G",
        "--",
        "drain",
        "--repo",
        repo,
    ]


def start_drain(path):
    """Start a drain on the listed repo `path`, detached from the server. Returns
    `(http_code, text)`: 200 once job-run accepted it, 409 with job-run's own words when it
    refused (already live, not enough memory), 404 for a path that is not a listed repo."""
    listed = {p for _, p in board_sources.active_repos()}
    if path not in {str(p) for p in listed}:
        return 404, f"{path} is not a listed repo"
    # job-run's output is the drain's too: it goes to a file the child keeps open.
    with tempfile.TemporaryFile("w+") as out:
        proc = subprocess.Popen(
            drain_command(path),
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            code = proc.wait(timeout=ADMISSION_SECONDS)
        except subprocess.TimeoutExpired:
            return 200, f"started drain-{Path(path).name}"
        out.seek(0)
        text = out.read().strip()
    if code == 0:
        return 200, text or f"started drain-{Path(path).name}"
    return 409, text or f"job-run refused with exit {code}"


def handle(path, body, snapshot=None):
    """Dispatch an authorised POST. Returns `(http_code, text)`. `snapshot` returns the
    board's state, which Drain all plans from."""
    if path == "/api/drain-all":
        import board_queue  # board_queue starts drains through this module

        return 200, json.dumps(board_queue.drain_all(snapshot()["rows"]))
    if path == "/api/drain":
        try:
            repo = json.loads(body or b"{}").get("repo")
        except ValueError:
            return 400, "body is not JSON"
        if not isinstance(repo, str):
            return 400, "no repo"
        return start_drain(repo)
    return 404, "not found"
