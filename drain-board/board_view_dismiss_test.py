"""Clear all from the phone: the one POST the view host accepts. It needs the view host's own
`https://` Origin and the page's separate view token, good for `/api/dismiss-all` only.

Blind to Tailscale itself: that `serve` terminates TLS and passes the tailnet name as `Host`
(with `X-Forwarded-For`) is its docs' word."""

import json
import re

from board_actions_test import post, recorder  # noqa: F401
from board_dismiss_test import handed_world
from board_testlib import page_token
from board_view_test import VIEW, request


def view_token(port):
    page = request(port, "/", VIEW)[1]
    return re.search(r'name="view-token" content="([^"]*)"', page).group(1)


def view_post(port, path, token="from-page", origin=f"https://{VIEW}", body=None):
    sent = json.dumps(body or {})
    headers = {
        "X-Forwarded-For": "100.64.0.9",
        "Content-Type": "application/json",
        "Content-Length": str(len(sent)),
    }
    if token == "from-page":
        token = view_token(port)
    if token is not None:
        headers["X-View-Token"] = token
    if origin is not None:
        headers["Origin"] = origin
    return request(port, path, VIEW, method="POST", headers=headers, body=sent)


def test_clear_all_on_the_view_host_hides_the_cards_and_they_stay_hidden(
    world, get, monkeypatch
):
    monkeypatch.setenv("DRAIN_BOARD_VIEW_HOST", VIEW)
    handed_world(world)
    (card,) = get()["needs_you"]
    sent = json.dumps({"keys": [card["key"]]})
    code, text = request(
        get.port,
        "/api/dismiss-all",
        VIEW,
        method="POST",
        headers={
            "X-Forwarded-For": "100.64.0.9",
            "Origin": f"https://{VIEW}",
            "X-View-Token": view_token(get.port),
            "Content-Length": str(len(sent)),
        },
        body=sent,
    )
    assert (code, text) == (200, "dismissed 1")
    assert get()["needs_you"] == []
    assert request(get.port, "/api/state", VIEW)[0] == 200
    assert json.loads(request(get.port, "/api/state", VIEW)[1])["needs_you"] == []


def test_a_view_dismiss_with_a_bad_token_or_origin_dismisses_nothing(
    world, get, monkeypatch
):
    monkeypatch.setenv("DRAIN_BOARD_VIEW_HOST", VIEW)
    handed_world(world)
    board_token = page_token(get.port)
    for kwargs in (
        {"token": None},
        {"token": "wrong"},
        {"token": board_token},  # the board token is not the view token
        {"origin": f"http://{VIEW}"},
        {"origin": "https://evil.example"},
        {"origin": None},
    ):
        code, _ = view_post(get.port, "/api/dismiss-all", **kwargs)
        assert code == 403, kwargs
    assert len(get()["needs_you"]) == 1


def test_every_other_view_post_is_refused_with_either_token(
    world, get, recorder, monkeypatch  # noqa: F811
):
    monkeypatch.setenv("DRAIN_BOARD_VIEW_HOST", VIEW)
    handed_world(world)
    (card,) = get()["needs_you"]
    for path in (
        "/api/dismiss",
        "/api/drain",
        "/api/triage",
        "/api/drain-all",
        "/api/triage-all",
        "/api/triage-next",
        "/api/focus",
    ):
        for token in (view_token(get.port), page_token(get.port)):
            code, _ = view_post(
                get.port, path, token=token, body={"key": card["key"], "repo": "x"}
            )
            assert code == 403, path
    assert len(get()["needs_you"]) == 1
    assert recorder.lines() == []


def test_the_tokens_are_separate_and_the_board_token_never_reaches_the_phone(
    world, get, monkeypatch
):
    monkeypatch.setenv("DRAIN_BOARD_VIEW_HOST", VIEW)
    page = request(get.port, "/", VIEW)[1]
    board = page_token(get.port)
    token = view_token(get.port)
    assert len(token) >= 20 and token != board
    assert board not in page
    assert board not in request(get.port, "/api/state", VIEW)[1]


def test_without_a_view_host_no_non_local_dismiss_is_accepted(world, get, monkeypatch):
    monkeypatch.delenv("DRAIN_BOARD_VIEW_HOST", raising=False)
    handed_world(world)
    for host in (VIEW, "evil.example"):
        for token in ("anything", page_token(get.port)):
            code, _ = request(
                get.port,
                "/api/dismiss-all",
                host,
                method="POST",
                headers={
                    "X-View-Token": token,
                    "X-Board-Token": token,
                    "Origin": f"https://{host}",
                    "Content-Length": "0",
                },
            )
            assert code == 403
    assert len(get()["needs_you"]) == 1


def test_a_forwarded_request_with_a_local_host_cannot_use_the_view_dismiss(
    world, get, monkeypatch
):
    monkeypatch.setenv("DRAIN_BOARD_VIEW_HOST", VIEW)
    handed_world(world)
    local = f"127.0.0.1:{get.port}"
    code, _ = request(
        get.port,
        "/api/dismiss-all",
        local,
        method="POST",
        headers={
            "X-Forwarded-For": "100.64.0.9",
            "X-View-Token": view_token(get.port),
            "Origin": f"https://{VIEW}",
            "Content-Length": "0",
        },
    )
    assert code == 403
    assert len(get()["needs_you"]) == 1


def test_only_the_view_hosts_own_page_carries_the_view_token(world, get, monkeypatch):
    monkeypatch.setenv("DRAIN_BOARD_VIEW_HOST", VIEW)
    assert view_token(get.port)
    local = f"127.0.0.1:{get.port}"
    for headers in ({}, {"X-Forwarded-For": "100.64.0.9"}):
        page = request(get.port, "/", local, headers=headers)[1]
        assert 'name="view-token" content=""' in page
