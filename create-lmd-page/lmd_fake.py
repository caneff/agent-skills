# test-only: the lmd_driver and tinyurl suites' fake LMD
"""The fake LMD that `lmd_driver.mjs`'s suites (`lmd_driver_test.py`, `lmd_driver_edit_test.py`) and
`tinyurl_test.py` drive: the served pages, the headless Chromium and the driver run. It holds no tests.

WSL `node` runs the driver against a headless Chromium, as Windows `node.exe` runs it against the stream
browser in real use. Chromium loads a fake LMD: the saved copies of the real upload and submit forms
(`fixtures/`), served by a local HTTP server that records every request and form it gets and answers with
pages carrying the ids. Each field the driver must set starts in the fake's forms at the value it must not
send, so a field the driver leaves alone shows in what the fake receives. Chromium is Playwright's
headless shell, found in Playwright's browser cache under the user's home directory as `node` is found on
PATH: a tool the machine has, read and never written. With none found a suite fails rather than skips, so
a green run always drove a browser.

Blind to: LMD changing its markup after the fixtures were saved, the real stream browser (Windows
`node.exe`, port 9334, the rig's profile) and its LMD login.
"""

import email.parser
import email.policy
import json
import os
import pwd
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
DRIVER = HERE / "lmd_driver.mjs"


def _swap(html, old, new):
    """`html` with its one `old` replaced by `new`; a fixture that lost `old` fails here, not in a test."""
    assert html.count(old) == 1, (old, html.count(old))
    return html.replace(old, new)


# The saved forms, with each field the driver must set started at the value it must not send: "others may
# use" checked, German text present, a timed activation chosen.
UPLOAD_PAGE = _swap(
    (HERE / "fixtures" / "lmd-upload.html").read_text(encoding="utf-8"),
    '<input type="checkbox" name="offen">',
    '<input type="checkbox" name="offen" checked>',
)
SUBMIT_PAGE = (HERE / "fixtures" / "lmd-submit.html").read_text(encoding="utf-8")
for _old, _new in [
    (
        '<textarea name="htmlcode" cols="60" rows="15"></textarea>',
        '<textarea name="htmlcode" cols="60" rows="15">Rätsel</textarea>',
    ),
    (
        '<textarea name="codedescr" cols="60" rows="5"></textarea>',
        '<textarea name="codedescr" cols="60" rows="5">Zeile 5</textarea>',
    ),
    (
        '<option value="ja">Yes, on:</option>\n<option value="nein" selected="">No</option>',
        '<option value="ja" selected="">Yes, on:</option>\n<option value="nein">No</option>',
    ),
]:
    SUBMIT_PAGE = _swap(SUBMIT_PAGE, _old, _new)
# A form check of the kind LMD may run: it stops the submit with an alert, which blocks the page's script.
ALERT_TEXT = "Bitte einen Namen eingeben."
ALERT_PAGE = _swap(
    SUBMIT_PAGE,
    "</body>",
    f"""<script>
document.querySelector('input[name=einstellen]').form.addEventListener('submit', (e) => {{
  e.preventDefault(); alert({json.dumps(ALERT_TEXT)}); }});
</script></body>""",
)
UPLOAD_PATH = "/Dateien/"
UPLOAD_POST = "/Dateien/index.php"
SUBMIT_PATH = "/Raetselportal/Eigene/einstellen.php"
PUZZLE_PATH = "/Raetselportal/Raetsel/zeigen.php"
OWN_PUZZLES_PATH = "/Raetselportal/Eigene/"
LOGIN_PAGE = """<!doctype html><html><body><h1>Login</h1>
<form action="?" method="POST"><input type="text" name="name"><input type="password" name="pwd">
<input type="hidden" name="hiddenaction" value="login"><input type="submit" name="login" value="Anmelden">
</form></body></html>"""
NEW_IMAGE_ID = "0100XY"
NEW_PUZZLE_ID = "000QRS"
SAVED = "The puzzle has been saved."


def _saved_page(link=True):
    """What live LMD answered "Create" with (seen on live LMD for Check-In, puzzle 000VX4): it stays on
    einstellen.php, says the puzzle was saved, links its edit and puzzle pages, and shows the form again."""
    to_page = (
        f'<a href="{PUZZLE_PATH}?id={NEW_PUZZLE_ID}">To the puzzle page</a>'
        if link
        else ""
    )
    notice = (
        f'<p>{SAVED}</p><p><a href="{SUBMIT_PATH}?id={NEW_PUZZLE_ID}">Edit Puzzle '
        f"{NEW_PUZZLE_ID}</a> {to_page}</p>"
    )
    return re.sub(r"(<body[^>]*>)", lambda m: m.group(1) + notice, SUBMIT_PAGE, count=1)


EDIT_ID = "000W0N"
CHANGED = "The puzzle has been changed."
OLD_HTML = "<p>Old page.</p>"


def _edit_page():
    """The edit form as LMD serves it (#1720's research note: no live copy was readable, so it is the submit
    fixture with the documented differences): no `Sudoku_JaNein`, submit "Change", every field pre-filled
    with the puzzle's current values. It inherits SUBMIT_PAGE's German text and its `frei` "ja" with the
    save-time date fields, so an edit that blanked or reset any of them posts a different value. It holds
    both `comment` and `frei`, which no live form does: `_edit_shape` cuts it to the shape served."""
    html = re.sub(
        r"<p>\s*First things first.*?</p>", "", SUBMIT_PAGE, count=1, flags=re.S
    )
    for old, new in [
        # where the id rides on the real form is not recorded (research note); the driver submits as served
        (
            '<form action="einstellen.php" method="POST">',
            f'<form action="einstellen.php?id={EDIT_ID}" method="POST">',
        ),
        ('name="name" value=""', 'name="name" value="Old Title"'),
        (
            '<textarea name="htmlcode_en" cols="60" rows="15"></textarea>',
            f'<textarea name="htmlcode_en" cols="60" rows="15">{OLD_HTML}</textarea>',
        ),
        ('name="code" value=""', 'name="code" value="OLDCODE"'),
        ('name="freetags" value=""', 'name="freetags" value="Old Tag"'),
        ('name="einstellen" value="Create"', 'name="einstellen" value="Change"'),
        # the revision comment an active puzzle's change requires (#1890, read live 2026-11-15), served empty
        (
            '<input type="submit" name="einstellen"',
            '<textarea name="comment" cols="60" rows="3"></textarea>\n<input type="submit" name="einstellen"',
        ),
        # served already scheduled, so a driver that forced "nein" or emptied the dates shows in what it posts
        (
            '<textarea name="codedescr_en" cols="60" rows="5"></textarea>',
            '<textarea name="codedescr_en" cols="60" rows="5">Old description.</textarea>',
        ),
        (
            'type="checkbox" name="label_3" value="1">',
            'type="checkbox" name="label_3" value="1" checked>',
        ),
    ]:
        html = _swap(html, old, new)
    return html


EDIT_PAGE = _edit_page()
assert "Sudoku_JaNein" not in EDIT_PAGE, "the edit page kept Sudoku_JaNein"

_ACTIVATION = r"<p>\s*Do you want to activate.*?</p>"
_COMMENT = r'<textarea name="comment".*?</textarea>'


def _edit_shape(shape):
    """The two edit forms live LMD serves (#2982, read 2026-12-16): an "active" puzzle's has `comment` and no
    `frei` or date fields, an "inactive" one's the reverse. "neither" is a form LMD is not known to serve."""
    cut = {
        "active": [_ACTIVATION],
        "inactive": [_COMMENT],
        "neither": [_ACTIVATION, _COMMENT],
    }
    html = EDIT_PAGE
    for pattern in cut[shape]:
        html, n = re.subn(pattern, "", html, flags=re.S)
        assert n == 1, (shape, pattern, n)
    return html


def _changed_page(id_=EDIT_ID, link=True, notice_text=CHANGED):
    to_page = f'<a href="{PUZZLE_PATH}?id={id_}">To the puzzle page</a>' if link else ""
    notice = f'<p>{notice_text}</p><p><a href="{SUBMIT_PATH}?id={id_}">Edit Puzzle {id_}</a> {to_page}</p>'
    return re.sub(r"(<body[^>]*>)", lambda m: m.group(1) + notice, EDIT_PAGE, count=1)


FORM_ERROR = "Please enter a name for the puzzle."
UPLOAD_ERROR = "Die Datei ist zu groß."
# A one-pixel PNG: the bytes the recorded upload must carry.
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360f8cfc0f01f0005fe02fea7d6a4"
    "5d0000000049454e44ae426082"
)
TEMPLATE = '<p>Rules here.</p>\n<a href="https://sudokupad.app/x"><img:{{IMAGE_ID}} width="420"></a>\n'
VALUES = {
    "slug": "test-puzzle",
    "title": "Test Puzzle",
    "code": "123456789",
    "difficulty": 4,
    "sudoku": "Ja",
    "labels": [3, 4],
    "freetags": "Killer (Variant), Arrows (Variant)",
    "codedescr_en": "Row 5, left to right.",
}
GERMAN_TEXT = ("htmlcode", "codedescr")
DATE_FIELDS = ("day", "month", "year", "hour", "min", "sec")


UPLOAD_FORM = re.compile(r'<form class="upload".*?</form>', re.S)
_forms = len(UPLOAD_FORM.findall(UPLOAD_PAGE))
assert _forms == 1, f"upload forms in the fixture: {_forms}"


def _upload_page(rows, form=True):
    """The upload fixture with `rows` (newest first, `(id, name)`) above its two made-up entries; without
    its upload form when `form` is false, as live LMD serves /Dateien/ right after an upload (seen on
    live LMD for Check-In: the reload showed only the file list)."""
    html = "".join(
        f'<tr><td><a href="/Dateien/index.php?id={i}">img</a></td><td>'
        f'<span class="upload_list_gross_name"><a href="/Dateien/index.php?id={i}">{n}</a></span><br>'
        f'<span class="upload_list_gross_id">ID: {i}</span><br></td></tr>'
        for i, n in rows
    )
    page = UPLOAD_PAGE if form else UPLOAD_FORM.sub("", UPLOAD_PAGE)
    return page.replace(
        '<table class="upload_list_gross">\n<tbody>',
        '<table class="upload_list_gross">\n<tbody>' + html,
        1,
    )


class FakeLmd:
    """The fake LMD's state: what it was sent, and how it answers (set per test)."""

    def __init__(self):
        self.requests = []  # (method, path) for every request
        self.uploads = []  # each a dict of field -> str, or bytes for the file
        self.submits = []  # each a dict of field -> list of str
        self.rows = []  # uploaded files, newest first, (id, name)
        self.upload_mode = "ok"  # ok | noid | login | nolist (the page after the upload has no file list)
        self.submit_mode = (
            "ok"  # ok | error | noid | nolink | elsewhere | alert | login
        )
        self.edit_mode = "ok"  # ok | error | nolink | nonotice | otherid | login | missing (no such puzzle: the form is absent)
        self.edit_shape = "active"  # active | inactive | neither (`_edit_shape`)


def _handler(lmd):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, body, status=200, headers=()):
            data = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            for k, v in headers:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = urllib.parse.urlsplit(self.path).path
            lmd.requests.append(("GET", self.path))
            if path in (UPLOAD_PATH, UPLOAD_POST):
                if lmd.upload_mode == "login":
                    return self._send(LOGIN_PAGE)
                if lmd.uploads and lmd.upload_mode == "nolist":
                    return self._send(
                        "<!doctype html><html><body><p>Wartungsarbeiten.</p></body></html>"
                    )
                return self._send(_upload_page(lmd.rows, form=not lmd.uploads))
            if path == SUBMIT_PATH and "id=" in urllib.parse.urlsplit(self.path).query:
                return self._send(
                    {
                        "login": LOGIN_PAGE,
                        "missing": "<html><body><p>No such puzzle.</p></body></html>",
                    }.get(lmd.edit_mode, _edit_shape(lmd.edit_shape))
                )
            if path == SUBMIT_PATH:
                return self._send(
                    {"login": LOGIN_PAGE, "alert": ALERT_PAGE}.get(
                        lmd.submit_mode, SUBMIT_PAGE
                    )
                )
            if path == OWN_PUZZLES_PATH:
                return self._send(
                    "<!doctype html><html><body><h1>Your puzzles</h1></body></html>"
                )
            if path == PUZZLE_PATH:
                return self._send(
                    "<!doctype html><html><body><h1>Test Puzzle</h1><a href='?aktivieren=1'>Aktivieren</a></body></html>"
                )
            return self._send("not found", 404)

        def do_POST(self):
            path = urllib.parse.urlsplit(self.path).path
            lmd.requests.append(("POST", self.path))
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            if path == UPLOAD_POST:
                msg = email.parser.BytesParser(policy=email.policy.default).parsebytes(
                    b"Content-Type: "
                    + self.headers["Content-Type"].encode()
                    + b"\r\n\r\n"
                    + body
                )
                fields = {}
                for part in msg.iter_parts():
                    name = part.get_param("name", header="content-disposition")
                    payload = part.get_payload(decode=True)
                    fields[name] = (
                        payload if part.get_filename() else payload.decode("utf-8")
                    )
                lmd.uploads.append(fields)
                if lmd.upload_mode == "ok":
                    lmd.rows.insert(0, (NEW_IMAGE_ID, fields.get("name", "")))
                    return self._send(_upload_page(lmd.rows, form=False))
                return self._send(
                    f"<!doctype html><html><body><p class='fehler'>{UPLOAD_ERROR}</p></body></html>"
                )
            if path == SUBMIT_PATH and "id=" in urllib.parse.urlsplit(self.path).query:
                lmd.submits.append(
                    urllib.parse.parse_qs(body.decode("utf-8"), keep_blank_values=True)
                )
                if lmd.edit_mode == "error":
                    return self._send(
                        f"<!doctype html><html><body><p class='fehler'>{FORM_ERROR}</p></body></html>"
                    )
                return self._send(
                    _changed_page(
                        id_="000ZZZ" if lmd.edit_mode == "otherid" else EDIT_ID,
                        link=lmd.edit_mode != "nolink",
                        notice_text="Saved."
                        if lmd.edit_mode == "nonotice"
                        else CHANGED,
                    )
                )
            if path == SUBMIT_PATH:
                lmd.submits.append(
                    urllib.parse.parse_qs(body.decode("utf-8"), keep_blank_values=True)
                )
                if lmd.submit_mode in ("ok", "nolink"):
                    return self._send(_saved_page(link=lmd.submit_mode == "ok"))
                if lmd.submit_mode == "elsewhere":
                    # an id on a page that is not the puzzle's: not the landing "Create" leads to
                    return self._send(
                        "",
                        302,
                        [("Location", f"{OWN_PUZZLES_PATH}?id={NEW_PUZZLE_ID}")],
                    )
                if lmd.submit_mode == "error":
                    return self._send(
                        f"<!doctype html><html><body><p class='fehler'>{FORM_ERROR}</p></body></html>"
                    )
                return self._send(
                    "<!doctype html><html><body><p>Thanks.</p></body></html>"
                )
            return self._send("not found", 404)

    return Handler


def _chromium():
    """The newest Playwright headless shell. The home directory comes from the user's account, not from
    HOME, so the lookup does not turn on what the shell exports."""
    cache = Path(pwd.getpwuid(os.getuid()).pw_dir) / ".cache" / "ms-playwright"
    found = sorted(
        cache.glob(
            "chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell"
        )
    )
    if not found:
        pytest.fail(
            f"no headless Chromium under {cache}: install Playwright's chromium_headless_shell"
        )
    return str(found[-1])


@pytest.fixture(scope="module")
def endpoint():
    """One headless Chromium for the module; its CDP endpoint. It resolves no host but loopback, so the
    fixtures' jQuery links fail fast instead of reaching the network."""
    profile = tempfile.mkdtemp(prefix="lmd-driver-chromium-")
    proc = subprocess.Popen(
        [
            _chromium(),
            "--remote-debugging-port=0",
            f"--user-data-dir={profile}",
            "--no-sandbox",
            # basic: no Linux secret store, whose D-Bus activation opens a keyring dialog on the WSLg desktop.
            "--no-first-run",
            "--password-store=basic",
            "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    port_file = Path(profile) / "DevToolsActivePort"
    deadline = time.monotonic() + 20
    while not (port_file.exists() and port_file.read_text().strip()):
        if time.monotonic() > deadline or proc.poll() is not None:
            proc.kill()
            pytest.fail("headless Chromium did not open its debug port within 20s")
        time.sleep(0.1)
    port = port_file.read_text().split()[0]
    yield f"http://127.0.0.1:{port}"
    proc.terminate()
    proc.wait(10)
    shutil.rmtree(profile, ignore_errors=True)


@pytest.fixture
def lmd():
    state = FakeLmd()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(state))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    state.base = f"http://127.0.0.1:{server.server_port}"
    yield state
    server.shutdown()
    server.server_close()


def run_driver(
    endpoint,
    lmd,
    tmp_path,
    values=None,
    template=TEMPLATE,
    png=PNG,
    timeout_ms=15000,
    extra=(),
):
    (tmp_path / "board.png").write_bytes(png)
    (tmp_path / "page.html").write_text(template, encoding="utf-8")
    (tmp_path / "values.json").write_text(
        json.dumps(values if values is not None else VALUES), encoding="utf-8"
    )
    return subprocess.run(
        [
            "node",
            str(DRIVER),
            "--endpoint",
            endpoint,
            "--base-url",
            lmd.base,
            "--png",
            str(tmp_path / "board.png"),
            "--template",
            str(tmp_path / "page.html"),
            "--values",
            str(tmp_path / "values.json"),
            "--timeout-ms",
            str(timeout_ms),
            *extra,
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )


def _assert_refused(result, *needles, posted=None):
    """`posted`: the {"uploaded", "image_id", "submitted"} record a failure once an image is on LMD prints on
    stdout; None, none."""
    assert result.returncode == 1, (result.returncode, result.stdout, result.stderr)
    if posted is None:
        assert result.stdout == "", (result.stdout, result.stderr)
    else:
        record = json.loads(result.stdout)
        assert {
            k: record[k] for k in ("uploaded", "image_id", "submitted")
        } == posted, record
        assert record["failed"] in result.stderr, (record, result.stderr)
    for needle in needles:
        assert needle in result.stderr, result.stderr
