"""The drain board's server: `127.0.0.1` only, port 4790 unless `DRAIN_BOARD_PORT` says
otherwise. `GET /` is the page, `GET /page.mjs` its module, `GET /api/state` the state
`GET /api/events` the same state as a server-sent-events stream (an event on connect, then
one whenever a drain's progress or exit file changes, and a slower refresh for the ticket
counts), `GET /api/ticket?repo=&number=` a hovercard's ticket and `GET /api/file?path=` a file a
Needs-you card links to (under the agent-jobs folder)."""

import contextlib
import json
import mimetypes
import os
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import board_actions
import board_queue
import board_sources
import board_state
import board_triage

HERE = Path(__file__).resolve().parent
PAGES = {
    "/": ("page.html", "text/html; charset=utf-8"),
    "/page.mjs": ("page.mjs", "text/javascript"),
}


def snapshot_state(cache, triage=None):
    repos = board_sources.active_repos()
    jobs = board_sources.drain_jobs()
    paths = {p for _, p in repos} | {j["repo"] for j in jobs if j["repo"]}
    counts = {p: cache.get(p) for p in sorted(paths)}
    state = board_state.build(repos, jobs, counts, time.time(), board_queue.read())
    if triage:
        state["triage_queue"] = triage.view()
    return state


TICK_SECONDS = 1.0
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
    sig.append(
        ("queue", tuple(board_queue.read()))
    )  # Drain all queued or started someone
    return sig


def event_stream(cache, write, tick, counts_every, triage=None):
    """Call `write(text)` with one `data:` event on entry, then one each time the drain files
    change (checked every `tick` seconds) or, every `counts_every` seconds, the state itself
    has changed (the ticket counts). An unchanged state sends nothing. Ends when `write`
    raises (the client dropped)."""
    sig = (drain_files_signature(), triage and triage.version)
    last = json.dumps(snapshot_state(cache, triage))
    write(f"data: {last}\n\n")
    next_counts = time.monotonic() + counts_every
    while True:
        time.sleep(tick)
        now = time.monotonic()
        new_sig = (drain_files_signature(), triage and triage.version)
        if new_sig == sig and now < next_counts:
            continue
        if now >= next_counts:
            next_counts = now + counts_every
        sig = new_sig
        body = json.dumps(snapshot_state(cache, triage))
        if body != last:
            last = body
            write(f"data: {body}\n\n")


def readable(raw):
    """The real path of the file `raw` names when it lies under the agent-jobs folder
    (symlinks and `..` resolved first), else None: nothing else on disk is served."""
    path = Path(os.path.realpath(Path(raw).expanduser()))
    root = Path(os.path.realpath(board_sources.jobs_dir()))
    return path if path.is_file() and root in path.parents else None


def known_repo(path):
    """Whether `path` is a repo the board lists or has seen a drain for; a hovercard
    runs `gh` only there."""
    return path in {p for _, p in board_sources.active_repos()} | {
        j["repo"] for j in board_sources.drain_jobs()
    }


def ticket_answer(query, tickets):
    """`(status, body)` for `/api/ticket?repo=<path>&number=<n>`: the ticket, or an
    error body the hovercard shows."""
    from urllib.parse import parse_qs

    args = parse_qs(query)
    repo = (args.get("repo") or [""])[0]
    number = (args.get("number") or [""])[0]
    if not number.isdigit() or not known_repo(repo):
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

        def do_GET(self):
            port = self.server.server_address[1]
            if self.headers.get("Host") not in (
                f"127.0.0.1:{port}",
                f"localhost:{port}",
            ):
                return self.send(403, "foreign Host", "text/plain")  # DNS rebinding
            route, _, query = self.path.partition("?")
            if route in PAGES:
                name, kind = PAGES[route]
                body = (HERE / name).read_bytes()
                if name == "page.html":
                    body = body.replace(b"__BOARD_TOKEN__", self.server.token.encode())
                return self.send(200, body, kind)
            if route == "/api/state":
                return self.send(
                    200,
                    json.dumps(snapshot_state(cache, self.server.triage)),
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
                    )
                return self.close_connection
            if route == "/api/ticket":
                code, body = ticket_answer(query, tickets)
                return self.send(code, json.dumps(body), "application/json")
            if route == "/api/file":
                from urllib.parse import parse_qs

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
            port = self.server.server_address[1]
            if self.headers.get("Host") not in (
                f"127.0.0.1:{port}",
                f"localhost:{port}",
            ):
                return self.send(403, "foreign Host", "text/plain")
            why = board_actions.refusal(self.headers, port, self.server.token)
            if why:
                return self.send(403, why, "text/plain")
            length = int(self.headers.get("Content-Length") or 0)
            code, text = board_actions.handle(
                self.path,
                self.rfile.read(length),
                lambda: snapshot_state(cache),
                self.server.triage,
            )
            return self.send(code, text, "text/plain; charset=utf-8")

        def log_message(self, *args):
            pass

    return Handler


def make_server(
    port=None,
    cache=None,
    tickets=None,
    tick=TICK_SECONDS,
    counts_every=COUNTS_EVERY_SECONDS,
    triage_poll=3.0,
):
    port = int(os.environ.get("DRAIN_BOARD_PORT", 4790)) if port is None else port
    cache = cache or board_sources.CountsCache()
    server = ThreadingHTTPServer(
        ("127.0.0.1", port), make_handler(cache, tickets or board_sources.TicketCache())
    )
    server.tick, server.counts_every = tick, counts_every
    server.triage = board_triage.TriageQueue(cache, triage_poll)
    server.token = secrets.token_urlsafe(24)  # put into the page; a POST must echo it
    keep_queue_moving(server)
    return server


def keep_queue_moving(server):
    """Whenever a drain has ended, the next queued repo is tried: the queue is advanced
    every `DRAIN_BOARD_QUEUE_SECONDS` (5) until the server shuts down."""
    seconds = float(os.environ.get("DRAIN_BOARD_QUEUE_SECONDS", 5))
    stopped = threading.Event()

    def loop():
        while not stopped.wait(seconds):
            board_queue.advance()

    shutdown = server.shutdown

    def stop():
        stopped.set()
        shutdown()

    server.shutdown = stop
    threading.Thread(target=loop, daemon=True).start()


if __name__ == "__main__":
    server = make_server()
    print(
        f"drain board listening on http://127.0.0.1:{server.server_address[1]}/",
        flush=True,
    )
    server.serve_forever()
