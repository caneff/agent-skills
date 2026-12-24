"""The board's view host: the one extra `Host` (`DRAIN_BOARD_VIEW_HOST`, a phone reaching the
board through `tailscale serve`) a GET answers to and a POST does only for Clear all (`board_view_dismiss_test.py`).

Blind to Tailscale itself: that `serve` passes the tailnet name as `Host` is its docs' word."""

import http.client
import re
import urllib.request

import board_server
from board_actions_test import post, recorder  # noqa: F401
from board_testlib import page_token

VIEW = "board.example.ts.net:8443"


def request(port, path, host, method="GET", headers=None, body=None):
    """`(status, body)` of a request carrying exactly this `Host`; an event stream is read to
    its first bytes only."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
    conn.putheader("Host", host)
    for k, v in (headers or {}).items():
        conn.putheader(k, v)
    conn.endheaders(body.encode() if body else None)
    response = conn.getresponse()
    body = response.read(200 if path == "/api/events" else None)
    conn.close()
    return response.status, body.decode()


def test_with_no_view_host_set_a_foreign_host_is_refused(world, get, monkeypatch):
    monkeypatch.delenv("DRAIN_BOARD_VIEW_HOST", raising=False)
    for path in ("/", "/api/state", "/api/events"):
        assert request(get.port, path, VIEW) == (403, "foreign Host")


def test_the_view_host_reads_and_any_other_foreign_host_is_still_refused(
    world, get, monkeypatch
):
    monkeypatch.setenv("DRAIN_BOARD_VIEW_HOST", VIEW)
    for path in ("/", "/api/state", "/api/events"):
        code, body = request(get.port, path, VIEW)
        assert code == 200 and body
        assert request(get.port, path, "evil.example") == (403, "foreign Host")
        assert request(get.port, path, "board.example.ts.net") == (403, "foreign Host")


def test_a_post_on_the_view_host_is_refused_with_a_valid_token_and_starts_nothing(
    world,
    get,
    recorder,  # noqa: F811
    monkeypatch,
):
    monkeypatch.setenv("DRAIN_BOARD_VIEW_HOST", VIEW)
    token = page_token(get.port)
    code, body = request(
        get.port,
        "/api/drain",
        VIEW,
        method="POST",
        headers={
            "X-Board-Token": token,
            "Origin": f"http://{VIEW}",
            "Content-Type": "application/json",
            "Content-Length": "0",
        },
    )
    assert (code, body) == (403, "not available on the view host")
    code, text = post(get, world.repos["alpha"], headers={"Host": VIEW})
    assert (code, text) == (403, "not available on the view host")
    assert recorder.lines() == []


def test_the_page_for_the_view_host_has_no_token_and_no_toolbar_buttons(
    world, get, monkeypatch
):
    monkeypatch.setenv("DRAIN_BOARD_VIEW_HOST", VIEW)
    page = request(get.port, "/", VIEW)[1]
    assert 'name="board-token" content=""' in page
    assert "__BOARD_TOKEN__" not in page
    for button in ("drain-all", "triage-all", "triage-next"):
        assert f'id="{button}"' not in page
    local = urllib.request.urlopen(f"http://127.0.0.1:{get.port}/").read().decode()
    assert re.search(r'name="board-token" content="[\w-]{20,}"', local)
    assert 'id="drain-all"' in local


def test_the_server_binds_loopback_only(world):
    server = board_server.make_server(port=0)
    try:
        assert server.server_address[0] == "127.0.0.1"
    finally:
        server.server_close()


def test_a_forwarded_request_is_read_only_whatever_its_host(world, get, recorder):  # noqa: F811
    """`tailscale serve` relays a tailnet client's own `Host`, so a client sending a local one
    must still get no token and no POST."""
    local = f"127.0.0.1:{get.port}"
    code, page = request(
        get.port, "/", local, headers={"X-Forwarded-For": "100.64.0.9"}
    )
    assert code == 200 and 'name="board-token" content=""' in page
    code, body = request(
        get.port,
        "/api/drain",
        local,
        method="POST",
        headers={
            "X-Forwarded-For": "100.64.0.9",
            "X-Board-Token": page_token(get.port),
            "Origin": f"http://{local}",
            "Content-Length": "0",
        },
    )
    assert (code, body) == (403, "forwarded request")
    assert recorder.lines() == []
