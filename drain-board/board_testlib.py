"""What the board suites share: a running board's state once the counts are in, its
event stream and page token, and the fixture helpers `stamp`, `row` and `label`."""

# test-only: the drain board suites' shared helpers

import json
import re
import socket
import time
import urllib.request
from datetime import UTC, datetime, timedelta


def counted_state(port, path="/api/state"):
    """The board's state once every row's ready count has arrived."""
    for _ in range(100):
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}") as r:
            state = json.loads(r.read())
        if all(x["ready"] is not None for x in state["rows"]):
            return state
        time.sleep(0.05)
    raise AssertionError("counts never arrived")


def page_token(port):
    """The control token the board put into its page."""
    page = urllib.request.urlopen(f"http://127.0.0.1:{port}/").read().decode()
    return re.search(r'name="board-token" content="([^"]+)"', page).group(1)


class EventStream:
    """`/api/events`, connected on the first read (after the test built its world).
    Calling it returns the next `data:` event's JSON; `socket.timeout` when none
    arrives in `timeout` seconds."""

    def __init__(self, port):
        self.port, self.sock, self.buffer = port, None, b""

    def __call__(self, timeout=5):
        if self.sock is None:
            self.sock = socket.create_connection(("127.0.0.1", self.port))
            self.sock.sendall(
                f"GET /api/events HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n\r\n".encode()
            )
        self.sock.settimeout(timeout)
        while b"\n\n" not in self.buffer.split(b"\r\n\r\n", 1)[-1]:
            self.buffer += self.sock.recv(65536)
        event, _, self.buffer = self.buffer.split(b"\r\n\r\n", 1)[-1].partition(b"\n\n")
        return json.loads(event.decode().removeprefix("data: "))

    def close(self):
        if self.sock is not None:
            self.sock.close()


def blocked_by(*nodes):
    """gh's real `blockedBy`: `{"nodes": [{"number", "state", ...}], "totalCount": n}`, as
    `gh issue list --json number,blockedBy` prints it. A node is `(number, state)`."""
    return {
        "nodes": [
            {
                "id": f"I_{n}",
                "number": n,
                "state": state,
                "title": f"t{n}",
                "url": f"u/{n}",
            }
            for n, state in nodes
        ],
        "totalCount": len(nodes),
    }


def stamp(days_ago):
    return (datetime.now(UTC) - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def row(state, name):
    return next(r for r in state["rows"] if r["name"] == name)


def label(*names):
    return [{"name": n} for n in names]
