"""`lmd_driver.mjs` posts a new puzzle to LMD: what a fake LMD receives, and what the driver reads back.

This and `lmd_driver_edit_test.py` (edit mode) are the end-to-end tests: they drive the driver, the half
of the skill that posts, through every acceptance criterion it carries, and `bash tests/all.sh` runs them.
The fake LMD, the browser and what both suites are blind to: `lmd_fake.py`.
"""
# ruff: noqa: F811  (`endpoint` and `lmd` are fixtures imported from lmd_fake)

import base64
import hashlib
import json
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from lmd_fake import (  # noqa: F401
    ALERT_TEXT,
    DATE_FIELDS,
    FORM_ERROR,
    GERMAN_TEXT,
    NEW_IMAGE_ID,
    NEW_PUZZLE_ID,
    PNG,
    PUZZLE_PATH,
    SAVED,
    SUBMIT_PATH,
    TEMPLATE,
    UPLOAD_ERROR,
    UPLOAD_PATH,
    VALUES,
    _assert_refused,
    endpoint,
    lmd,
    run_driver,
)


def test_upload_carries_the_png_author_created_and_the_unchecked_box(
    endpoint, lmd, tmp_path
):
    result = run_driver(endpoint, lmd, tmp_path)
    assert result.returncode == 0, result.stderr
    [upload] = lmd.uploads
    assert upload["datei"] == PNG
    assert upload["anmerkung"] == "author created"
    assert upload["name"] == "test-puzzle"
    assert "offen" not in upload


def test_submit_fills_english_fields_only_with_the_values_given(
    endpoint, lmd, tmp_path
):
    result = run_driver(endpoint, lmd, tmp_path)
    assert result.returncode == 0, result.stderr
    [submit] = lmd.submits
    one = {k: v[0] for k, v in submit.items() if len(v) == 1}
    assert one["htmlcode_en"] == TEMPLATE.replace("{{IMAGE_ID}}", NEW_IMAGE_ID).replace(
        "\n", "\r\n"
    )
    assert one["codedescr_en"] == "Row 5, left to right."
    assert [one[k] for k in GERMAN_TEXT] == ["", ""]
    assert one["frei"] == "nein"
    assert [one[k] for k in DATE_FIELDS] == [""] * 6
    assert (one["name"], one["code"], one["dif"], one["Sudoku_JaNein"]) == (
        "Test Puzzle",
        "123456789",
        "4",
        "Ja",
    )
    assert sorted(k for k in submit if k.startswith("label_")) == [
        "label_3",
        "label_4",
    ]
    assert one["freetags"] == "Killer (Variant), Arrows (Variant)"
    assert one["einstellen"] == "Create"


def test_prints_the_ids_lmd_issued_and_the_page_html_and_never_activates(
    endpoint, lmd, tmp_path
):
    result = run_driver(endpoint, lmd, tmp_path)
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert (out["image_id"], out["puzzle_id"]) == (NEW_IMAGE_ID, NEW_PUZZLE_ID)
    assert out["puzzle_url"] == f"{lmd.base}{PUZZLE_PATH}?id={NEW_PUZZLE_ID}"
    assert f'<img:{NEW_IMAGE_ID} width="420">' in out["html"]
    assert not any("aktiv" in p.lower() for _, p in lmd.requests)


def test_a_form_error_page_after_create_exits_with_its_text(endpoint, lmd, tmp_path):
    lmd.submit_mode = "error"
    _assert_refused(
        run_driver(endpoint, lmd, tmp_path),
        'no puzzle id after "Create"',
        FORM_ERROR,
        posted={"uploaded": True, "image_id": NEW_IMAGE_ID, "submitted": True},
    )


def test_no_puzzle_id_after_create_exits_non_zero(endpoint, lmd, tmp_path):
    lmd.submit_mode = "noid"
    _assert_refused(
        run_driver(endpoint, lmd, tmp_path),
        'no puzzle id after "Create"',
        "Thanks.",
        posted={"uploaded": True, "image_id": NEW_IMAGE_ID, "submitted": True},
    )


@pytest.mark.parametrize("page", ["upload", "submit"])
def test_a_login_page_exits_before_anything_is_sent(endpoint, lmd, tmp_path, page):
    setattr(lmd, f"{page}_mode", "login")
    _assert_refused(
        run_driver(endpoint, lmd, tmp_path),
        "login page",
        "not logged in",
        posted=None
        if page == "upload"
        else {"uploaded": True, "image_id": NEW_IMAGE_ID, "submitted": False},
    )
    assert lmd.submits == []
    assert len(lmd.uploads) == (0 if page == "upload" else 1)


def test_no_new_image_id_after_upload_exits_before_the_submit(endpoint, lmd, tmp_path):
    lmd.upload_mode = "noid"
    lmd.rows = [
        ("0099ZZ", "test-puzzle")
    ]  # an earlier upload under the same name is not this one
    _assert_refused(
        run_driver(endpoint, lmd, tmp_path),
        'no new image named "test-puzzle"',
        UPLOAD_ERROR,
        posted={"uploaded": True, "image_id": None, "submitted": False},
    )
    assert len(lmd.uploads) == 1
    assert not any(p.startswith(SUBMIT_PATH) for _, p in lmd.requests)


def test_a_failure_after_the_upload_post_records_the_upload(endpoint, lmd, tmp_path):
    # The POST went out, so an image may be on LMD with no id read: the record says so, or a rerun uploads twice.
    lmd.upload_mode = "nolist"
    _assert_refused(
        run_driver(endpoint, lmd, tmp_path),
        "upload list",
        "Wartungsarbeiten.",
        posted={"uploaded": True, "image_id": None, "submitted": False},
    )
    assert len(lmd.uploads) == 1 and lmd.submits == []


def test_image_id_reuses_an_uploaded_image_and_uploads_nothing(endpoint, lmd, tmp_path):
    result = run_driver(endpoint, lmd, tmp_path, extra=("--image-id", "001626"))
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert (out["image_id"], out["puzzle_id"]) == ("001626", NEW_PUZZLE_ID)
    [submit] = lmd.submits
    assert '<img:001626 width="420">' in submit["htmlcode_en"][0]
    assert lmd.uploads == [] and not any(
        p.startswith(UPLOAD_PATH) for _, p in lmd.requests
    )


def test_a_failure_with_a_reused_image_records_it(endpoint, lmd, tmp_path):
    lmd.submit_mode = "error"
    _assert_refused(
        run_driver(endpoint, lmd, tmp_path, extra=("--image-id", "001626")),
        FORM_ERROR,
        posted={"uploaded": False, "image_id": "001626", "submitted": True},
    )


@pytest.mark.parametrize("bad", ["", "00 16", "<img:1>"])
def test_a_malformed_image_id_is_a_usage_error(endpoint, lmd, tmp_path, bad):
    result = run_driver(endpoint, lmd, tmp_path, extra=("--image-id", bad))
    assert result.returncode == 2 and "--image-id" in result.stderr, result.stderr
    assert lmd.requests == []


def test_a_code_with_characters_lmd_strips_exits_before_any_upload(
    endpoint, lmd, tmp_path
):
    _assert_refused(
        run_driver(endpoint, lmd, tmp_path, values={**VALUES, "code": "12_3.4"}),
        "would strip",
        '"_."',
    )
    assert lmd.requests == []


def test_no_cdp_endpoint_exits_non_zero(lmd, tmp_path):
    _assert_refused(
        run_driver("http://127.0.0.1:9", lmd, tmp_path),
        "no CDP endpoint at http://127.0.0.1:9",
    )


@pytest.mark.parametrize("mode", ["ok", "error", "alert"])
def test_the_driver_closes_its_tab(endpoint, lmd, tmp_path, mode):
    lmd.submit_mode = mode
    run_driver(endpoint, lmd, tmp_path)
    with urllib.request.urlopen(f"{endpoint}/json/list") as r:
        urls = [t["url"] for t in json.load(r)]
    assert lmd.requests and not [u for u in urls if u.startswith(lmd.base)]


def test_sudoku_nein_is_the_choice_sent(endpoint, lmd, tmp_path):
    result = run_driver(endpoint, lmd, tmp_path, values={**VALUES, "sudoku": "Nein"})
    assert result.returncode == 0, result.stderr
    [submit] = lmd.submits
    assert submit["Sudoku_JaNein"] == ["Nein"]


def test_a_saved_notice_with_no_puzzle_page_link_is_a_refusal(endpoint, lmd, tmp_path):
    lmd.submit_mode = "nolink"
    _assert_refused(
        run_driver(endpoint, lmd, tmp_path),
        'no puzzle id after "Create"',
        SAVED,
        posted={"uploaded": True, "image_id": NEW_IMAGE_ID, "submitted": True},
    )


def test_an_id_on_a_page_other_than_the_puzzles_is_a_refusal(endpoint, lmd, tmp_path):
    lmd.submit_mode = "elsewhere"
    _assert_refused(
        run_driver(endpoint, lmd, tmp_path),
        'no puzzle id after "Create"',
        "Your puzzles",
        posted={"uploaded": True, "image_id": NEW_IMAGE_ID, "submitted": True},
    )


def test_an_alert_on_the_page_is_dismissed_and_is_a_refusal(endpoint, lmd, tmp_path):
    lmd.submit_mode = "alert"
    _assert_refused(
        run_driver(endpoint, lmd, tmp_path),
        "alert dialog, dismissed unanswered",
        ALERT_TEXT,
    )
    assert lmd.submits == []


@pytest.mark.parametrize(
    "values, template, png, message",
    [
        (
            VALUES,
            TEMPLATE,
            PNG + bytes(4194304 - len(PNG) + 1),
            "over LMD's upload limit of 4194304",
        ),
        (VALUES, "<p>No image.</p>", PNG, "no {{IMAGE_ID}} placeholder"),
        (
            {**VALUES, "difficulty": 0},
            TEMPLATE,
            PNG,
            "values.difficulty must be 1-5, got 0",
        ),
        (
            {**VALUES, "difficulty": 6},
            TEMPLATE,
            PNG,
            "values.difficulty must be 1-5, got 6",
        ),
        (
            {**VALUES, "labels": [3, 25]},
            TEMPLATE,
            PNG,
            "label 25 (Online solving tool) is never used",
        ),
        *[
            (
                {k: v for k, v in VALUES.items() if k != key},
                TEMPLATE,
                PNG,
                f'the values file has no "{key}"',
            )
            for key in ("sudoku", "labels", "freetags")
        ],
    ],
    ids=[
        "png-over-4MiB",
        "no-placeholder",
        "difficulty-0",
        "difficulty-6",
        "label-25",
        "no-sudoku",
        "no-labels",
        "no-freetags",
    ],
)
def test_bad_inputs_exit_before_any_request(
    endpoint, lmd, tmp_path, values, template, png, message
):
    _assert_refused(
        run_driver(endpoint, lmd, tmp_path, values=values, template=template, png=png),
        message,
    )
    assert lmd.requests == []


def test_a_label_the_form_lacks_exits_before_the_submit(endpoint, lmd, tmp_path):
    _assert_refused(
        run_driver(endpoint, lmd, tmp_path, values={**VALUES, "labels": [3, 999]}),
        "no label 999",
        posted={"uploaded": True, "image_id": NEW_IMAGE_ID, "submitted": False},
    )
    assert lmd.submits == []


class FakeCdp:
    """A CDP endpoint that hands out one tab and then stalls: the websocket handshake never completes
    (`handshake`), or it completes and no command is ever answered (`commands`); or /json/new answers
    with a body that is not JSON (`notjson`)."""

    def __init__(self, mode):
        self.mode = mode
        self.requests = []


def _cdp_handler(cdp):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _hold(self):
            """Keep the connection open, saying nothing, until the driver hangs up."""
            while self.rfile.read(1):
                pass

        def do_PUT(self):
            """/json/new: the one tab."""
            cdp.requests.append(urllib.parse.urlsplit(self.path).path)
            port = self.server.server_port
            body = (
                b"<html>not a tab</html>"
                if cdp.mode == "notjson"
                else json.dumps(
                    {
                        "id": "T1",
                        "webSocketDebuggerUrl": f"ws://127.0.0.1:{port}/devtools/page/T1",
                    }
                ).encode()
            )
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = urllib.parse.urlsplit(self.path).path
            cdp.requests.append(path)
            if path == "/devtools/page/T1":
                if cdp.mode == "commands":
                    accept = base64.b64encode(
                        hashlib.sha1(
                            (
                                self.headers["Sec-WebSocket-Key"]
                                + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
                            ).encode()
                        ).digest()
                    )
                    self.wfile.write(
                        b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                        b"Connection: Upgrade\r\nSec-WebSocket-Accept: "
                        + accept
                        + b"\r\n\r\n"
                    )
                    self.wfile.flush()
                self._hold()
                return
            self.send_response(200)  # /json/close/<id>
            self.send_header("Content-Length", "0")
            self.end_headers()

    return Handler


@pytest.mark.parametrize(
    "mode, message",
    [
        ("handshake", "did not open within 1000 ms"),
        ("commands", "CDP Page.enable got no answer within 1000 ms"),
        ("notjson", "answered with a body that is not JSON: <html>not a tab</html>"),
    ],
)
def test_a_stalled_or_garbled_cdp_endpoint_exits_and_closes_the_tab(
    lmd, tmp_path, mode, message
):
    cdp = FakeCdp(mode)
    server = ThreadingHTTPServer(("127.0.0.1", 0), _cdp_handler(cdp))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        started = time.monotonic()
        result = run_driver(
            f"http://127.0.0.1:{server.server_port}", lmd, tmp_path, timeout_ms=1000
        )
        _assert_refused(result, message)
        assert (
            time.monotonic() - started < 10
        )  # the 1 s deadline held, not run_driver's 60 s kill
        assert ("/json/close/T1" in cdp.requests) == (mode != "notjson")
    finally:
        server.shutdown()
        server.server_close()
