"""The drain board's control endpoints. A POST is accepted only from the board's own
page: it carries the token the server put into the page at start, and its `Origin` is the
board's own address. Either failing refuses the request before anything starts."""

import contextlib
import hmac
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

import board_dismissed
import board_sources

ADMISSION_SECONDS = 3  # the first wait for job-run's refusal, before asking its status
LAUNCH_LOCK_SECONDS = 65  # job-run waits up to 60 s on its launch lock before admitting
FIRST_READ_SECONDS = 120  # how long a started drain may take to say its first line
RATE_LIMIT = re.compile(
    r"API rate limit (already )?exceeded|secondary rate limit", re.I
)
TOKEN_HEADER = "X-Board-Token"
VIEW_TOKEN_HEADER = "X-View-Token"
VIEW_PATH = "/api/dismiss-all"  # the one POST the view host accepts


def local_hosts(port):
    """The `Host` values the board answers to; its `Origin` is `http://` and one of these."""
    return (f"127.0.0.1:{port}", f"localhost:{port}")


def view_host():
    """The one extra `Host` a GET answers to (the phone's tailnet name, port included), named
    by `DRAIN_BOARD_VIEW_HOST`; None when unset or empty. Its one POST is `VIEW_PATH`."""
    return os.environ.get("DRAIN_BOARD_VIEW_HOST") or None


def refusal(headers, port, token):
    """Why a POST must not run, or None when it came from the board's own page."""
    if headers.get("Origin") not in {f"http://{h}" for h in local_hosts(port)}:
        return "foreign Origin"
    if not hmac.compare_digest(headers.get(TOKEN_HEADER) or "", token):
        return "missing or wrong token"
    return None


def view_refusal(path, headers, host, token):
    """Why a POST on the view host must not run, or None: only `VIEW_PATH`, from the view
    host's own `https://` Origin (`tailscale serve` terminates TLS), with the view token the
    page carries, which is not the board token and opens nothing else."""
    if path != VIEW_PATH:
        return "not available on the view host"
    if headers.get("Origin") != f"https://{host}":
        return "foreign Origin"
    if not hmac.compare_digest(headers.get(VIEW_TOKEN_HEADER) or "", token):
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
        "3G",
        "--",
        "drain",
        "--repo",
        repo,
    ]


def unlisted(path):
    """`(http_code, text)` refusing a path that is not a listed repo, else None. A
    REPOS.md that cannot be read is said as such, not as an unlisted repo."""
    try:
        repos = board_sources.listed_repos()
    except board_sources.ReposUnreadable as err:
        return 503, str(err)
    if str(path) not in {p for _, p in repos}:
        return 404, f"{path} is not a listed repo"
    return None


def admission(proc, name):
    """`"started"` once `job-run --status <name>` says the run is alive, job-run's exit
    code when it ended first (a refusal), or `"silent"` when neither happened within
    `LAUNCH_LOCK_SECONDS`. job-run can wait on its launch lock before it admits or
    refuses, so a launch still running is not yet a start."""
    give_up = time.monotonic() + LAUNCH_LOCK_SECONDS
    wait = ADMISSION_SECONDS
    while True:
        try:
            return proc.wait(timeout=wait)
        except subprocess.TimeoutExpired:
            pass
        if board_sources.job_status(name) == "alive":
            return "started"
        if time.monotonic() > give_up:
            return "silent"
        wait = 1


def first_read(name, since_ns):
    """`(http_code, text)` once the drain `name`, which job-run has alive, is past its
    first GitHub read, else None (it has said nothing yet). Read from its job folder's
    files written since `since_ns` (an older run's are not this one's): 200 when it has
    said a line or ended cleanly, 429 when it ended non-zero on a GitHub rate-limit line,
    409 when it ended non-zero otherwise. Alive is not past the first read: a drain that
    exits at its first `gh` call was alive for a moment. drain prints nothing before that
    read, so its first line is the proof; `exit` is read first, so a drain that ends
    between the two reads is not taken for one still running."""
    folder = board_sources.jobs_dir() / name
    ended = None
    with contextlib.suppress(OSError):
        if (folder / "exit").stat().st_mtime_ns >= since_ns:
            ended = board_sources.read_exit(folder)
    lines = []
    with contextlib.suppress(OSError):
        if (folder / "progress").stat().st_mtime_ns >= since_ns:
            lines = [
                m.group(2)
                for m in map(
                    board_sources.LINE.match,
                    (folder / "progress").read_text(errors="replace").splitlines(),
                )
                if m
            ]
    if ended is None:
        return (200, f"started {name}") if lines else None
    if ended.get("rc") == "0":
        return 200, f"started {name}"
    last = lines[-1] if lines else f"drain exited with rc={ended.get('rc')}"
    # Only the line the drain died on: a ticket title in an earlier line may say anything.
    return (429 if RATE_LIMIT.search(last) else 409), last


def wait_past_first_read(name, since_ns):
    """`first_read`'s answer once there is one; 504 when the drain said nothing in
    `FIRST_READ_SECONDS`."""
    give_up = time.monotonic() + FIRST_READ_SECONDS
    while True:
        seen = first_read(name, since_ns)
        if seen:
            return seen
        if time.monotonic() > give_up:
            return (
                504,
                f"{name} said nothing in {FIRST_READ_SECONDS} s: not past its first GitHub read",
            )
        time.sleep(0.2)


def start_drain(path):
    """Start a drain on the listed repo `path`, detached from the server. Returns
    `(http_code, text)`: 200 once job-run started it and the drain is past its first
    GitHub read, 409 with job-run's own words when it refused (already live, not enough
    memory) or the drain exited at once, 429 when GitHub's rate limit refused the drain,
    404 for a path that is not a listed repo, 502 when job-run could not be run, 504 when
    job-run neither started nor refused, or the drain said nothing."""
    refused = unlisted(path)
    if refused:
        return refused
    name = f"drain-{Path(path).name}"
    # job-run says a refusal on stderr; the drain's own output, which job-run tees to
    # stdout for the whole run, is not kept here: its progress file is the record.
    since_ns = time.time_ns()
    with tempfile.TemporaryFile("w+") as err:
        try:
            proc = subprocess.Popen(
                drain_command(path),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=err,
                start_new_session=True,
            )
        except OSError as exc:
            return 502, f"could not run job-run: {exc}"
        code = admission(proc, name)
        err.seek(0)
        text = err.read().strip()
    if code in ("started", 0):
        return wait_past_first_read(name, since_ns)
    if code == "silent":
        return (
            504,
            f"job-run neither started nor refused {name} in {LAUNCH_LOCK_SECONDS} s",
        )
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


def triage_agent(path):
    """The herdr agent name of the repo's triage session; Triage all watches for it."""
    return f"triage-{Path(path).name}"


def start_triage(path):
    """Open a Claude session running `/triage` on the listed repo `path`: a new tab in
    the repo's herdr workspace when it has one, else a new workspace. `(http_code, text)`."""
    refused = unlisted(path)
    if refused:
        return refused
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
        agent = triage_agent(path)
        herdr("agent", "start", agent, "--kind", "claude", "--pane", pane)
        herdr("agent", "prompt", agent, "/triage")
    except (RuntimeError, KeyError, TypeError) as err:
        return 502, str(err)
    return 200, f"started /triage in {name}"


def focus_tab(path):
    """Focus the repo's herdr tab the way `flow/bin/herdr-focus-latest` does: the
    workspace first (what moves the visible client), then the agent in it."""
    refused = unlisted(path)
    if refused:
        return refused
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


def dismiss(body, snapshot, everything):
    """Hide the Needs-you card whose `key` the body names, or (all) every card shown now that
    the body's `keys` lists, else every card shown now. Only a key
    on the board now is taken, so the file holds no stray ones. `(http_code, text)`."""
    keys = [c["key"] for c in snapshot()["needs_you"]]
    try:
        asked = json.loads(body or b"{}")
    except ValueError:
        return 400, "body is not JSON"
    if not isinstance(asked, dict):
        return 400, "body is not an object"
    if everything:
        # The keys the page drew, so a card that arrived since is not cleared unseen.
        seen = asked.get("keys")
        if seen is not None and not (
            isinstance(seen, list) and all(isinstance(k, str) for k in seen)
        ):
            return 400, "keys is not a list of strings"
        chosen = keys if seen is None else [k for k in keys if k in seen]
    else:
        key = asked.get("key")
        if not isinstance(key, str):
            return 400, "no key"
        if key not in keys:
            return 404, "no such card"
        chosen = [key]
    try:
        board_dismissed.add(chosen)
    except (OSError, ValueError) as err:
        return 500, f"could not save the dismissal: {err}"
    return 200, f"dismissed {len(chosen)}"


ONE_REPO = {
    "/api/drain": start_drain,
    "/api/triage": start_triage,
    "/api/focus": focus_tab,
}


def handle(path, body, snapshot, triage):
    """Dispatch an authorised POST. Returns `(http_code, text)`. `snapshot` returns the
    board's state, which Drain all plans from; `triage` is the server's Triage all queue."""
    if path in ("/api/dismiss", "/api/dismiss-all"):
        return dismiss(body, snapshot, path == "/api/dismiss-all")
    if path == "/api/triage-all":
        return triage.start_all()
    if path == "/api/triage-next":
        return triage.next()
    if path == "/api/drain-all":
        import board_queue  # board_queue starts drains through this module

        try:
            return 200, json.dumps(board_queue.drain_all(snapshot()["rows"]))
        except (board_queue.QueueUnreadable, OSError) as err:
            return 500, str(err)
    if path in ONE_REPO:
        repo, error = repo_of(body)
        return error or ONE_REPO[path](repo)
    return 404, "not found"
