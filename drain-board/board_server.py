"""The drain board's server: `127.0.0.1` only, port 4790 unless `DRAIN_BOARD_PORT` says
otherwise. `GET /` is the page, `GET /page.mjs` its module, `GET /api/state` the state
`GET /api/events` the same state as a server-sent-events stream (an event on connect, then
one whenever a drain's progress or exit file changes, and a slower refresh for the ticket
counts), `GET /api/ticket?repo=&number=` a hovercard's ticket and `GET /api/file?path=` a file a
Needs-you card links to (under the agent-jobs folder or drain's log folder)."""

import contextlib
import json
import mimetypes
import os
import re
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parent))
import board_actions
import board_dismissed
import board_memory
import board_merges
import board_queue
import board_sources
import board_state
import board_triage

HERE = Path(__file__).resolve().parent
PAGES = {
    "/": ("page.html", "text/html; charset=utf-8"),
    "/page.mjs": ("page.mjs", "text/javascript"),
    "/render.mjs": ("render.mjs", "text/javascript"),
}


def shown_tickets(state):
    """The `(repo path, number)` of every ticket the page shows: in flight, done, and on a
    Needs-you card, for the repos on the Active list (the only ones a hovercard answers)."""
    listed = {r["path"] for r in state["rows"] if r["listed"]}
    shown = set()
    for r in state["rows"]:
        v = r["view"]
        if r["listed"]:
            shown.update(
                (r["path"], n)
                for n in [
                    *((v["bundle"] or {}).get("tickets") or []),
                    *(n for b in v["done"] for n in b["tickets"]),
                ]
            )
    for c in state["needs_you"]:
        if c["repo"] in listed:
            shown.update((c["repo"], n) for n in c["tickets"])
    return shown


def snapshot_state(cache, triage, tickets):
    """The page's state now: `board_state.build` over the sources, plus each row's GitHub
    name, the Triage all queue, and the tickets it shows sent to be prefetched."""
    repos = board_sources.active_repos()
    jobs = board_sources.drain_jobs()
    paths = {p for _, p in repos} | {j["repo"] for j in jobs if j["repo"]}
    counts = {p: cache.get(p) for p in sorted(paths)}
    now = time.time()
    state = board_state.build(
        repos,
        jobs,
        counts,
        now,
        board_queue.peek(),
        board_memory.memory_figure(),
        board_merges.remember(jobs, now),
        board_dismissed.load_or_empty(),
        cores=board_memory.cores_figure(),
    )
    for r in state["rows"]:
        r["slug"] = board_sources.github_slug(r["path"])
        # An epoch while the row still shows a saved count, else None.
        r["counts_saved_at"] = cache.saved_at(r["path"])
    state["triage_queue"] = triage.view()
    state["drain_hold"] = board_queue.held()
    tickets.prefetch(shown_tickets(state))
    return state


# A new progress line reaches an open page inside 1 s (spec story 16).
TICK_SECONDS = 0.25
COUNTS_EVERY_SECONDS = 15.0


def drain_files_signature():
    """What changes when a drain writes: the drain folders and each progress and exit file's
    mtime and size, and the Drain all queue."""
    sig = []
    for folder in sorted(board_sources.jobs_dir().glob("drain-*")):
        for name in ("progress", "exit"):
            try:
                st = (folder / name).stat()
                sig.append((folder.name, name, st.st_mtime_ns, st.st_size))
            except OSError:
                sig.append((folder.name, name, None, None))
    sig.append(("hold", board_queue.held()))
    sig.append(("queue", tuple(board_queue.peek())))  # Drain all queued or started one
    return sig


def watched(triage):
    """What an open page is updated for at once: a drain's files, the Triage all queue, and
    the memory figure arriving after a page opened without a current one."""
    unread = board_memory.memory_figure() is None
    return drain_files_signature(), triage.version, unread, board_dismissed.version()


def event_stream(cache, write, tick, counts_every, triage, tickets, stopped):
    """Call `write(text)` with one `data:` event on entry, then one each time `watched`
    changes (checked every `tick` seconds) or, every `counts_every` seconds, the state itself
    has changed (the ticket counts). An unchanged state sends nothing. Ends when `write`
    raises (the client dropped) or `stopped` (an Event) is set (the server shut down)."""
    sig = watched(triage)
    last = json.dumps(snapshot_state(cache, triage, tickets))
    write(f"data: {last}\n\n")
    next_counts = time.monotonic() + counts_every
    while True:
        if stopped.wait(tick):
            return
        now = time.monotonic()
        new_sig = watched(triage)
        if new_sig == sig and now < next_counts:
            continue
        if now >= next_counts:
            next_counts = now + counts_every
        sig = new_sig
        body = json.dumps(snapshot_state(cache, triage, tickets))
        if body != last:
            last = body
            write(f"data: {body}\n\n")


def readable(raw):
    """The real path of the file `raw` names when it lies under the agent-jobs folder or
    drain's log folder, where a Needs-you card's seam log is (symlinks and `..` resolved
    first), else None: nothing else on disk is served."""
    path = Path(os.path.realpath(Path(raw).expanduser()))
    roots = {
        Path(os.path.realpath(d))
        for d in (board_sources.jobs_dir(), board_sources.drain_log_dir())
    }
    return path if path.is_file() and roots & set(path.parents) else None


def known_repo(path):
    """Whether `path` is a repo on the Active list; a hovercard runs `gh` only there.
    Drain jobs are not listed for this: it costs a status read per drain."""
    return path in {p for _, p in board_sources.active_repos()}


def ticket_answer(query, tickets):
    """`(status, body)` for `/api/ticket?repo=<path>&number=<n>`: the ticket, or an
    error body the hovercard shows."""
    args = parse_qs(query)
    repo = (args.get("repo") or [""])[0]
    number = (args.get("number") or [""])[0]
    if not re.fullmatch(r"[0-9]+", number) or not known_repo(repo):
        return 400, {"error": "unknown repo or ticket number"}
    ticket, why = tickets.get(repo, int(number))
    return (200, ticket) if ticket else (502, {"error": why})


def make_handler(cache, tickets):
    class Handler(BaseHTTPRequestHandler):
        def send(self, code, body, kind):
            data = body if isinstance(body, bytes) else body.encode()
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def foreign_host(self):
            """A Host the board does not answer to: DNS rebinding."""
            port = self.server.server_address[1]
            return self.headers.get("Host") not in board_actions.local_hosts(port)

        def forwarded(self):
            """Whether a proxy relayed this request: `tailscale serve` sets `X-Forwarded-For`
            itself, so a tailnet client cannot drop it (or lie its way past with a local
            `Host`). Nothing local sends it."""
            return "X-Forwarded-For" in self.headers

        def on_view_host(self):
            """Whether `Host` is the view host, the one extra host a GET answers to."""
            host = board_actions.view_host()
            return host is not None and self.headers.get("Host") == host

        def do_GET(self):
            # Read-only, with no board token: on the view host or through a proxy.
            view = self.on_view_host() or self.forwarded()
            if self.foreign_host() and not self.on_view_host():
                return self.send(403, "foreign Host", "text/plain")
            route, _, query = self.path.partition("?")
            if route in PAGES:
                name, kind = PAGES[route]
                body = (HERE / name).read_bytes()
                if name == "page.html":
                    token = b"" if view else self.server.token.encode()
                    body = body.replace(b"__BOARD_TOKEN__", token)
                    # Only the view host's own page gets the dismiss-all token: a forwarded
                    # request with a local Host stays read-only.
                    mine = (
                        self.server.view_token.encode() if self.on_view_host() else b""
                    )
                    body = body.replace(b"__VIEW_TOKEN__", mine)
                    if view:  # the toolbar's three action buttons never reach the phone
                        body = re.sub(
                            rb"<button id=\"[a-z-]+\"[^>]*>[^<]*</button> ?", b"", body
                        )
                    first = json.dumps(
                        snapshot_state(cache, self.server.triage, tickets)
                    )
                    body = body.replace(
                        b"__BOARD_STATE__", first.replace("<", "\\u003c").encode()
                    )
                return self.send(200, body, kind)
            if route == "/api/state":
                return self.send(
                    200,
                    json.dumps(snapshot_state(cache, self.server.triage, tickets)),
                    "application/json",
                )
            if route == "/api/events":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()

                def write(text):
                    self.wfile.write(text.encode())
                    self.wfile.flush()

                with contextlib.suppress(OSError, ValueError):  # the client went away
                    event_stream(
                        cache,
                        write,
                        self.server.tick,
                        self.server.counts_every,
                        self.server.triage,
                        tickets,
                        self.server.stopped,
                    )
                return self.close_connection
            if route == "/api/ticket":
                code, body = ticket_answer(query, tickets)
                return self.send(code, json.dumps(body), "application/json")
            if route == "/api/file":
                path = readable((parse_qs(query).get("path") or [""])[0])
                if path is None:
                    return self.send(404, "no such file", "text/plain")
                kind = (
                    "text/plain; charset=utf-8"
                    if path.suffix in (".log", ".txt", ".md", ".json")
                    else (
                        mimetypes.guess_type(path.name)[0] or "application/octet-stream"
                    )
                )
                return self.send(200, path.read_bytes(), kind)
            return self.send(404, "not found", "text/plain")

        def do_POST(self):
            if self.on_view_host():
                why = board_actions.view_refusal(
                    self.path,
                    self.headers,
                    board_actions.view_host(),
                    self.server.view_token,
                )
                if why:
                    return self.send(403, why, "text/plain")
            else:
                if self.forwarded():
                    return self.send(403, "forwarded request", "text/plain")
                if self.foreign_host():
                    return self.send(403, "foreign Host", "text/plain")
                port = self.server.server_address[1]
                why = board_actions.refusal(self.headers, port, self.server.token)
                if why:
                    return self.send(403, why, "text/plain")
            length = int(self.headers.get("Content-Length") or 0)
            code, text = board_actions.handle(
                self.path,
                self.rfile.read(length),
                lambda: snapshot_state(cache, self.server.triage, tickets),
                self.server.triage,
            )
            return self.send(code, text, "text/plain; charset=utf-8")

        def log_message(self, *args):
            pass

    return Handler


def make_server(
    port=None,
    tick=TICK_SECONDS,
    counts_every=COUNTS_EVERY_SECONDS,
    triage_poll=3.0,
):
    port = int(os.environ.get("DRAIN_BOARD_PORT", 4790)) if port is None else port
    cache = board_sources.CountsCache()
    tickets = board_sources.TicketCache()
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(cache, tickets))
    server.stopped = threading.Event()  # set at shutdown: streams and prefetch end
    server.tick, server.counts_every = tick, counts_every
    server.tickets, server.counts = tickets, cache
    server.triage = board_triage.TriageQueue(cache, triage_poll)
    server.token = secrets.token_urlsafe(24)  # put into the page; a POST must echo it
    server.view_token = secrets.token_urlsafe(
        24
    )  # the view host's page: dismiss-all only
    keep_queue_moving(server)
    return server


def drains_ended():
    """What changes when a drain ends: each drain folder's `exit` file and its mtime."""
    ended = []
    for folder in sorted(board_sources.jobs_dir().glob("drain-*")):
        with contextlib.suppress(OSError):
            ended.append((folder.name, (folder / "exit").stat().st_mtime_ns))
    return ended


def keep_queue_moving(server):
    """Whenever a drain ends, the next queued repo is tried: the drains' exit files are
    looked at every `DRAIN_BOARD_QUEUE_SECONDS` (5), and the queue advances when one
    appears or changes, and once at start for a drain that ended while the board was
    down. A pass that fails is said on stderr and the loop goes on."""
    seconds = float(os.environ.get("DRAIN_BOARD_QUEUE_SECONDS", 5))
    stopped = threading.Event()

    def loop():
        seen = None
        while not stopped.wait(seconds):
            looked_at = (
                drains_ended(),
                board_queue.held(),
            )  # a lifted hold is a change
            if looked_at == seen:
                continue
            seen = looked_at
            try:
                board_queue.advance()
            except Exception as err:  # the queue must outlive one bad pass
                print(f"drain board: the queue did not advance: {err}", file=sys.stderr)
                seen = None  # try again at the next look

    shutdown = server.shutdown

    def stop():
        stopped.set()
        server.stopped.set()
        server.tickets.close()
        server.counts.close()
        shutdown()

    server.shutdown = stop
    threading.Thread(target=loop, daemon=True).start()


def warm(server):
    """Read the state once in the background, so the first page after a start finds the job
    statuses and GitHub names already read. A failure here is the page's own to show."""

    def read():
        with contextlib.suppress(Exception):
            snapshot_state(server.counts, server.triage, server.tickets)

    thread = threading.Thread(target=read, daemon=True)
    thread.start()
    return thread


if __name__ == "__main__":
    server = make_server()
    warm(server)
    print(
        f"drain board listening on http://127.0.0.1:{server.server_address[1]}/",
        flush=True,
    )
    server.serve_forever()
