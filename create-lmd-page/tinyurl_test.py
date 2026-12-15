"""`tinyurl.mjs` turns a Penpa+ link into a TinyURL through a Chrome it drives: what a fake
tinyurl.com receives, what the script prints, and when it prints nothing. Also the two halves that
keep a long Penpa+ link off a page: the page links what `tinyurl.mjs` prints, and `lmd_driver.mjs`
refuses a Penpa+ link in an `href`.

Chromium and the fake LMD are `lmd_fake.py`'s. Blind to: tinyurl.com itself (its
`api-create.php` answer and its redirect), the real stream browser and Windows `node.exe`.
"""

import re
import shlex
import subprocess
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from lmd_fake import HERE, TEMPLATE, endpoint, lmd, run_driver  # noqa: F401

# `&`, `#`, `%`, `+`, `=` and `/`: each changes the link if it is not encoded whole.
LONG = "https://swaroopg92.github.io/penpa-edit/#m=solve&p=1Vbd+b9s/2EH%3D&a=RZBR" + (
    "Cs/A" * 400
)


class FakeTinyUrl:
    """`api-create.php?url=<long>` answers the short link as text; the short link answers 301 to it."""

    def __init__(self, mode="ok"):
        outer = self
        self.asked = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, status, body="", headers=()):
                self.send_response(status)
                for name, value in headers:
                    self.send_header(name, value)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(body.encode())

            def do_GET(self):
                url = urllib.parse.urlsplit(self.path)
                if url.path == "/api-create.php":
                    outer.asked.append(urllib.parse.parse_qs(url.query)["url"][0])
                    if mode == "challenge":
                        return self._send(200, "Just a moment...")
                    return self._send(200, f"{outer.base}/yz5abc")
                if url.path != "/yz5abc" or mode == "no-redirect":
                    return self._send(200, "a page")
                to = outer.asked[-1] + ("x" if mode == "other-target" else "")
                return self._send(301, headers=[("Location", to)])

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()


def shorten(cdp, tiny, *args):
    return subprocess.run(
        [
            *("node", str(HERE / "tinyurl.mjs"), "--endpoint", cdp),
            *("--base-url", tiny.base, "--timeout-ms", "15000", *args),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_prints_the_short_link_that_redirects_to_the_exact_url(endpoint):  # noqa: F811
    with FakeTinyUrl() as tiny:
        r = shorten(endpoint, tiny, "--url", LONG)
    assert r.returncode == 0, r.stderr
    assert r.stdout == f"{tiny.base}/yz5abc\n"
    assert tiny.asked == [LONG]


@pytest.mark.parametrize(
    "mode,said",
    [
        ("other-target", "redirects to"),
        ("no-redirect", "answered 200, not a redirect"),
        ("challenge", "answered with no short link: Just a moment..."),
    ],
)
def test_a_link_that_is_not_proven_is_not_printed(endpoint, mode, said):  # noqa: F811
    with FakeTinyUrl(mode) as tiny:
        r = shorten(endpoint, tiny, "--url", LONG)
    assert r.returncode == 1 and r.stdout == "", r
    assert r.stderr.startswith("tinyurl: "), r.stderr
    assert said in r.stderr, r.stderr


def test_the_skills_own_command_shortens(endpoint):  # noqa: F811
    """§ Output step 1's command, WSL `node` for `node.exe` and the fake's ports for the real ones."""
    skill = (HERE / "SKILL.md").read_text(encoding="utf-8")
    [command] = [line.strip() for line in skill.splitlines() if "tinyurl.mjs)" in line]
    with FakeTinyUrl() as tiny:
        for old, new in [
            ("node.exe", "node"),
            (
                '"$(wslpath -w ~/.agents/skills/create-lmd-page/tinyurl.mjs)"',
                shlex.quote(str(HERE / "tinyurl.mjs")),
            ),
            ("http://127.0.0.1:9334", f"{endpoint} --base-url {tiny.base}"),
            ("'<penpa-url>'", shlex.quote(LONG)),
        ]:
            assert command.count(old) == 1, old
            command = command.replace(old, new)
        r = subprocess.run(
            ["bash", "-c", command], capture_output=True, text=True, timeout=60
        )
    assert (r.returncode, r.stdout) == (0, f"{tiny.base}/yz5abc\n"), r.stderr


def test_a_missing_url_is_a_usage_error(endpoint):  # noqa: F811
    with FakeTinyUrl() as tiny:
        r = shorten(endpoint, tiny)
    assert r.returncode == 2 and "--url is required" in r.stderr, r
    assert tiny.asked == []


@pytest.mark.parametrize(
    "link",
    [
        f'href="{LONG.replace("&", "&amp;")}"',
        'href="https://opt-pan.github.io/penpa-edit/?m=solve&amp;p=abc"',
        'href="https://swaroopg92.github.io/penpa-edit/index.html#m=solve"',
        "href='https://swaroopg92.github.io/penpa-edit#m=solve'",
        "href=https://swaroopg92.github.io/penpa-edit/#m=solve",
    ],
    ids=["long", "query", "index-html", "no-slash", "unquoted"],
)
def test_the_driver_refuses_a_page_linking_a_long_penpa_url(
    endpoint,  # noqa: F811
    lmd,  # noqa: F811
    tmp_path,
    link,
):
    template = TEMPLATE + f"<a {link}>Penpa+</a>\n"
    r = run_driver(endpoint, lmd, tmp_path, template=template)
    assert r.returncode == 1 and "Penpa+ link in an href" in r.stderr, r
    assert r.stderr.startswith("lmd_driver: the page has a Penpa+"), r.stderr
    assert lmd.requests == []


def test_the_scripts_import_only_node_builtins_and_each_other():
    for name in ("lmd_driver.mjs", "lmd_inputs.mjs", "tinyurl.mjs", "cdp.mjs"):
        source = (HERE / name).read_text(encoding="utf-8")
        for module in re.findall(r'^import .* from "([^"]+)";', source, re.M):
            assert module.startswith("node:") or module in (
                "./cdp.mjs",
                "./lmd_inputs.mjs",
            ), (name, module)
