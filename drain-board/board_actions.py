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


HERDR_SECONDS = 40  # `agent start` waits up to 30 s for the session to be ready


def herdr(*args):
    """Run `herdr` and return its parsed JSON `result`; raises RuntimeError with herdr's
    own words when it fails or answers something that is not JSON."""
    try:
        done = subprocess.run(
            ["herdr", *args], capture_output=True, text=True, timeout=HERDR_SECONDS
        )
    except (OSError, subprocess.TimeoutExpired) as err:
        raise RuntimeError(f"herdr {' '.join(args[:2])}: {err}") from err
    if done.returncode != 0:
        words = (done.stderr or done.stdout).strip()
        raise RuntimeError(f"herdr {' '.join(args[:2])} failed: {words}")
    try:
        return json.loads(done.stdout)["result"]
    except (ValueError, KeyError, TypeError) as err:
        raise RuntimeError(f"herdr {' '.join(args[:2])}: unreadable answer") from err


def repo_workspace(path):
    """The id of the herdr workspace open on the repo checkout `path`, else None: the one
    whose checkout is `path`, failing that the one labelled with its directory name."""
    spaces = herdr("workspace", "list")["workspaces"]
    for ws in spaces:
        if ws.get("worktree", {}).get("checkout_path") == path:
            return ws["workspace_id"]
    for ws in spaces:
        if ws.get("label") == Path(path).name:
            return ws["workspace_id"]
    return None


def listed_repo(path):
    return str(path) in {str(p) for _, p in board_sources.active_repos()}


def start_triage(path):
    """Open a Claude session running `/triage` on the listed repo `path`: a new tab in
    the repo's herdr workspace when it has one, else a new workspace. `(http_code, text)`."""
    if not listed_repo(path):
        return 404, f"{path} is not a listed repo"
    name = Path(path).name
    try:
        ws = repo_workspace(path)
        if ws:
            made = herdr(
                "tab",
                "create",
                "--workspace",
                ws,
                "--cwd",
                path,
                "--label",
                "triage",
                "--focus",
            )
        else:
            made = herdr(
                "workspace", "create", "--cwd", path, "--label", name, "--focus"
            )
        pane = made["root_pane"]["pane_id"]
        agent = f"triage-{name}"
        herdr("agent", "start", agent, "--kind", "claude", "--pane", pane)
        herdr("agent", "prompt", agent, "/triage")
    except (RuntimeError, KeyError, TypeError) as err:
        return 502, str(err)
    return 200, f"started /triage in {name}"


def focus_tab(path):
    """Focus the repo's herdr tab the way `flow/bin/herdr-focus-latest` does: the
    workspace first (what moves the visible client), then the agent in it."""
    if not listed_repo(path):
        return 404, f"{path} is not a listed repo"
    try:
        ws = repo_workspace(path)
        if ws is None:
            return 404, f"no herdr tab is open for {Path(path).name}"
        agents = [
            a for a in herdr("agent", "list")["agents"] if a.get("workspace_id") == ws
        ]
        agents.sort(key=lambda a: a.get("cwd") != path)  # the one at the repo first
        herdr("workspace", "focus", ws)
        if agents:
            herdr("agent", "focus", agents[0]["pane_id"])
    except (RuntimeError, KeyError, TypeError) as err:
        return 502, str(err)
    return 200, f"focused {Path(path).name}"


def repo_of(body):
    """`(repo, error)` from a POST body: the `repo` string, or `(None, (code, text))`."""
    try:
        repo = json.loads(body or b"{}").get("repo")
    except ValueError:
        return None, (400, "body is not JSON")
    if not isinstance(repo, str):
        return None, (400, "no repo")
    return repo, None


def handle(path, body, snapshot=None, triage=None):
    """Dispatch an authorised POST. Returns `(http_code, text)`. `snapshot` returns the
    board's state, which Drain all plans from; `triage` is the server's Triage all queue."""
    if path in ("/api/triage-all", "/api/triage-next") and triage:
        return triage.start_all() if path == "/api/triage-all" else triage.next()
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
    if path in ("/api/triage", "/api/focus"):
        repo, error = repo_of(body)
        if error:
            return error
        return (start_triage if path == "/api/triage" else focus_tab)(repo)
    return 404, "not found"
