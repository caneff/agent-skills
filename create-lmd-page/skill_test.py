"""Structure test for the create-lmd-page flow: the checks SKILL.md runs around the
driver, the template's `<p>` measure, and the scripts it calls (extractor `solution`,
board_png with Pillow and the renderer faked).

Runs nothing from ~/src/sudokupad-render, ~/src/sudokupad-art or
~/src/twitch-rules-scroller. Blind to: whether a model follows the prose, the
`lmd_archive` command itself (sudokupad-art's), the rig's stream gate and
stream-browser launch, the driver (lmd_driver_test.py), and a real render or a
real OBS.
"""

import json
import re
import subprocess
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SKILL = (HERE / "SKILL.md").read_text()
sys.path.insert(0, str(HERE))
import board_png
import extract_puzzle


def section(name):
    m = re.search(rf"^## {name}\n(.*?)(?=^## |\Z)", SKILL, re.S | re.M)
    assert m, f"SKILL.md has no '## {name}' section"
    return m.group(1)


def test_extractor_outputs_solution_from_a_sudokumaker_blob():
    blob = json.dumps(
        {
            "metadata": {
                "title": "T",
                "author": "A",
                "rules": "R",
                "solution": "123456789",
            }
        }
    )
    assert extract_puzzle.parse_blob(blob)["solution"] == "123456789"


def test_extractor_solution_is_null_without_one():
    no_key = json.dumps({"metadata": {"title": "T", "rules": "R"}})
    empty = json.dumps({"metadata": {"title": "T", "rules": "R", "solution": ""}})
    legacy = "{t:'T',rules:'R'}"
    for blob in (no_key, empty, legacy):
        assert extract_puzzle.parse_blob(blob)["solution"] is None, blob


def test_extractor_solution_from_a_legacy_blob():
    assert (
        extract_puzzle.parse_blob("{t:'T',rules:'R',solution:'4321'}")["solution"]
        == "4321"
    )


class FakeImage:
    """The slice of a PIL image fit() touches. `thumbnail` shrinks in place keeping the aspect
    ratio, as Pillow's does; `saved` records the size each save wrote, by path."""

    LANCZOS = "lanczos"

    def __init__(self, size, saved):
        self.width, self.height = self.size = size
        self.saved = saved

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def load(self):
        pass

    def copy(self):
        return self

    def thumbnail(self, box, method):
        scale = min(box[0] / self.width, box[1] / self.height, 1)
        self.size = (
            max(1, round(self.width * scale)),
            max(1, round(self.height * scale)),
        )

    def save(self, path):
        self.saved[str(path)] = self.size


def fake_pil(monkeypatch, size):
    saved = {}
    image = types.SimpleNamespace(
        open=lambda png: FakeImage(size, saved), LANCZOS=FakeImage.LANCZOS
    )
    monkeypatch.setitem(sys.modules, "PIL", types.SimpleNamespace(Image=image))
    return saved


def test_fit_shrinks_a_board_over_800_in_place(monkeypatch):
    saved = fake_pil(monkeypatch, (1536, 1200))
    size = board_png.fit("b.png")
    assert saved == {"b.png": size}
    assert max(size) <= 800 and abs(size[0] / size[1] - 1536 / 1200) < 0.01


@pytest.mark.parametrize("size", [(600, 600), (800, 800), (800, 300)])
def test_fit_leaves_a_board_inside_800_alone(monkeypatch, size):
    saved = fake_pil(monkeypatch, size)
    assert board_png.fit("b.png") == size
    assert saved == {}


@pytest.fixture
def renderer(monkeypatch):
    """sudokupad-render's codec and render_real, faked; `shot` is what screenshot() does."""
    calls = types.SimpleNamespace(shots=None, shot=lambda out: out.write_bytes(b"png"))

    def screenshot(shots, grid):
        calls.shots, calls.grid = shots, grid
        calls.shot(shots[0][1])

    codec = types.SimpleNamespace(
        load=lambda link: ("puzzle", link), dump_scl=lambda p: f"scl of {p[1]}"
    )
    render_real = types.SimpleNamespace(
        scl_file=lambda png: Path(png).with_suffix(".scl.txt"), screenshot=screenshot
    )
    monkeypatch.setitem(
        sys.modules,
        "sudokupad_render",
        types.SimpleNamespace(codec=codec, render_real=render_real),
    )
    return calls


@pytest.mark.parametrize(
    "link, grid",
    [
        ("https://sudokupad.app/x", True),
        ("https://sudokupad.app/x?setting-nogrid=true", False),
        ("https://sudokupad.app/x?setting-nogrid=1", False),
        ("https://sudokupad.app/x?setting-nogrid=false", True),
    ],
)
def test_the_grid_follows_the_links_nogrid_setting(
    renderer, monkeypatch, tmp_path, link, grid
):
    # Check-In's ?setting-nogrid=true link rendered with SudokuPad's grid over its frame (seen on live LMD).
    monkeypatch.setattr(board_png, "fit", lambda png: (1, 1))
    board_png.render(link, tmp_path / "board.png")
    assert renderer.grid is grid


def test_render_draws_the_link_with_its_grid_and_returns_the_fitted_size(
    renderer, monkeypatch, tmp_path
):
    monkeypatch.setattr(board_png, "fit", lambda png: (700, 650))
    out = tmp_path / "work" / "board.png"
    assert board_png.render("https://sudokupad.app/x", out) == (700, 650)
    assert (
        renderer.shots == [(out.with_suffix(".scl.txt"), out)] and renderer.grid is True
    )
    assert out.with_suffix(".scl.txt").read_text() == "scl of https://sudokupad.app/x"
    assert out.read_bytes() == b"png"


def test_render_deletes_the_png_when_the_renderer_fails_after_writing_it(
    renderer, tmp_path
):
    def half_done(out):
        out.write_bytes(b"partial")
        raise RuntimeError("renderer died")

    renderer.shot = half_done
    out = tmp_path / "board.png"
    with pytest.raises(RuntimeError, match="renderer died"):
        board_png.render("x", out)
    assert not out.exists()


def test_render_deletes_the_png_when_the_fit_fails(renderer, monkeypatch, tmp_path):
    monkeypatch.setattr(
        board_png, "fit", lambda png: (_ for _ in ()).throw(OSError("bad png"))
    )
    out = tmp_path / "board.png"
    with pytest.raises(OSError, match="bad png"):
        board_png.render("x", out)
    assert not out.exists()


def output_command(marker):
    """The one SKILL.md command line containing `marker`, as a shell command."""
    lines = [
        l.strip()
        for l in section("Output").splitlines()
        if marker in l and l.strip().startswith("cd ")
    ]
    assert len(lines) == 1, (marker, lines)
    return lines[0]


def run_in(work, command):
    command = command.replace("cd ~/lmd-pages/work/<slug>", f"cd {work}", 1)
    assert command.startswith(f"cd {work} "), command
    return subprocess.run(["bash", "-c", command], capture_output=True, text=True)


def post_with_a_fake_driver(work):
    """The Post command with the driver replaced by one that writes a fresh puzzle."""
    command, n = re.subn(
        r"node\.exe .*> driver\.json$",
        """echo '{"puzzle_id": "999"}' > driver.json""",
        output_command("lmd_driver.mjs"),
    )
    assert n == 1
    return run_in(work, command)


def test_post_refuses_when_driver_json_holds_an_earlier_puzzle(tmp_path):
    earlier = (
        '{"image_id": "5", "puzzle_id": "12345", "puzzle_url": "u", "html": "h"}\n'
    )
    (tmp_path / "driver.json").write_text(earlier)
    r = post_with_a_fake_driver(tmp_path)
    assert r.returncode != 0 and "already holds puzzle 12345" in r.stderr, r.stderr
    assert (tmp_path / "driver.json").read_text() == earlier


@pytest.mark.parametrize(
    "image_id, image",
    [("0100XY", "image 0100XY"), (None, "an uploaded image whose id was not read")],
)
@pytest.mark.parametrize(
    "submitted, clicked", [(True, ", Create clicked"), (False, "")]
)
def test_post_refuses_after_an_earlier_failure_past_the_upload(
    tmp_path, image_id, image, submitted, clicked
):
    earlier = (
        json.dumps(
            {
                "failed": "no puzzle id",
                "uploaded": image_id is None,
                "image_id": image_id,
                "submitted": submitted,
            }
        )
        + "\n"
    )
    (tmp_path / "driver.json").write_text(earlier)
    r = post_with_a_fake_driver(tmp_path)
    assert r.returncode != 0, r
    assert (
        f"an earlier run failed with {image} on LMD{clicked}: no puzzle id" in r.stderr
    ), r.stderr
    assert (tmp_path / "driver.json").read_text() == earlier


@pytest.mark.parametrize("earlier", [None, ""])
def test_post_runs_the_driver_with_no_earlier_output(tmp_path, earlier):
    if earlier is not None:
        (tmp_path / "driver.json").write_text(earlier)
    r = post_with_a_fake_driver(tmp_path)
    assert r.returncode == 0, r.stderr
    assert json.loads((tmp_path / "driver.json").read_text()) == {"puzzle_id": "999"}


def check_driver_output(work, text):
    (work / "driver.json").write_text(text)
    return run_in(work, output_command("miss=["))


def test_driver_output_check_passes_a_whole_output_and_prints_the_id(tmp_path):
    r = check_driver_output(
        tmp_path,
        '{"image_id": "5", "puzzle_id": "12345", "puzzle_url": "u", "html": "h"}\n',
    )
    assert r.returncode == 0 and r.stdout.strip() == "12345", r


@pytest.mark.parametrize(
    "text, missing",
    [
        ("", "puzzle_id, puzzle_url, html"),
        ('{"puzzle_id": "1", "html": "h"}', "puzzle_url"),
        ('{"puzzle_id": "", "puzzle_url": "u", "html": "h"}', "puzzle_id"),
        ('{"puzzle_id": "1", "puzzle_url": "u", "html": null}', "html"),
    ],
)
def test_driver_output_check_fails_on_a_missing_or_empty_key(tmp_path, text, missing):
    r = check_driver_output(tmp_path, text)
    assert r.returncode != 0 and r.stderr.strip() == f"driver.json lacks {missing}", (
        r.stderr
    )


# LMD's base.css caps `p, li` at 35em, so every <p> the template emits must carry max-width: none.

TEMPLATE = (HERE / "reference" / "template.md").read_text()


def test_every_template_p_uncaps_lmds_35em_measure():
    emitted = re.sub(
        r"<!--.*?-->", "", TEMPLATE, flags=re.S
    )  # comments mention <p> in prose
    tags = re.findall(r"<p\b[^>]*>", emitted)
    assert tags, "template.md emits no <p>; the check below would pass for nothing"
    bare = [t for t in tags if "max-width: none" not in t]
    assert not bare, f"<p> without max-width: none: {bare}"


def test_template_ends_with_a_quiet_twitch_signoff_below_the_rules():
    # #1943: one shared skeleton serves both layouts, so one line covers both.
    emitted = re.sub(r"<!--.*?-->", "", TEMPLATE, flags=re.S)
    m = re.search(
        r'</aside>.*?(<div[^>]*>\s*<a href="https://www\.twitch\.tv/chinstrap45"([^>]*)>'
        r"(.*?)</a>\s*</div>)\s*</section>",
        emitted,
        flags=re.S,
    )
    assert m, (
        "no Twitch sign-off link between the Rules card and the closing </section>"
    )
    style, inner = m.group(2), m.group(3)
    assert "text-decoration: none" in style and "font-weight: normal" in style
    assert "color: #889" in style, (
        "sign-off text must stay the muted grey, not Play Now's #557"
    )
    assert re.search(r"font-size: 0\.8em", m.group(1).split("<a", 1)[0]), (
        "sign-off must be smaller than Play Now"
    )
    # A CSS-drawn glyph (000W76): LMD strips <svg>, an <img:ID> glyph becomes a second og:image (Discord shows it),
    # and a raw <img src> in the link is stripped together with the link text.
    assert "<svg" not in inner and "<img" not in inner and "#9146FF" in inner
    assert inner.rstrip().endswith("Watch me solve live")
    assert "twitch.tv" not in re.sub(r"<[^>]*>", "", inner), (
        "the URL must not be visible"
    )


# ---- § Edit a live page (#1720) ----


def test_edit_section_runs_the_stream_gate_before_the_driver():
    edit = " ".join(section("Edit a live page").split())
    assert edit.index("stream gate") < edit.index("lmd_driver.mjs")
    assert "Output steps 3 and 4" in edit
    assert "--edit <id>" in edit and "--template" in edit


def test_edit_section_never_activates_and_reuses_the_one_archive_call():
    raw = section("Edit a live page")
    edit = " ".join(raw.split())
    assert 'never clicks "Aktivieren"' in edit
    assert "§ Archive's command" in edit and "--lmd <id>" in edit
    assert not [
        l for l in raw.splitlines() if "lmd_archive.py" in l
    ]  # the one archive call stays in § Archive


# ---- § Output step 9: open the posted page for Chris (#2167) ----


class FakeStreamBrowser:
    """A DevTools endpoint as Chrome serves it: `/json/new` answers a PUT only (a GET is 405), and
    `/json/activate/<id>` a GET. Every request is recorded as (method, path)."""

    def __init__(self, activate_status=200):
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _answer(self, status, body):
                outer.requests.append((self.command, self.path))
                self.send_response(status)
                self.end_headers()
                self.wfile.write(body.encode())

            def do_PUT(self):
                if self.path.startswith("/json/new?"):
                    self._answer(200, json.dumps({"id": "TAB1"}))
                else:
                    self._answer(404, "")

            def do_GET(self):
                if self.path == "/json/activate/TAB1":
                    self._answer(activate_status, "Target activated")
                else:
                    self._answer(405, "")

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()


def open_the_page(work, browser, url="http://lmd.test/zeigen.php?id=000WB3"):
    """The hand-off's open command, WSL `node` for Windows `node.exe`, the fake's port for 9334."""
    (work / "driver.json").write_text(json.dumps({"puzzle_url": url}))
    command = output_command("/json/new?").replace("node.exe", "node")
    assert "127.0.0.1:9334" in command
    return run_in(work, command.replace("127.0.0.1:9334", f"127.0.0.1:{browser.port}"))


def test_hand_off_opens_the_page_in_a_new_tab_and_brings_it_to_the_front(tmp_path):
    url = "http://lmd.test/zeigen.php?id=000WB3"
    with FakeStreamBrowser() as browser:
        r = open_the_page(tmp_path, browser, url)
    assert r.returncode == 0, r.stderr
    assert browser.requests == [
        ("PUT", f"/json/new?{url}"),
        ("GET", "/json/activate/TAB1"),
    ]


def test_hand_off_open_fails_without_a_puzzle_url_and_sends_nothing(tmp_path):
    with FakeStreamBrowser() as browser:
        (tmp_path / "driver.json").write_text("{}")
        command = output_command("/json/new?").replace("node.exe", "node")
        r = run_in(
            tmp_path, command.replace("127.0.0.1:9334", f"127.0.0.1:{browser.port}")
        )
    assert r.returncode != 0 and "KeyError" in r.stderr, r
    assert browser.requests == []


def test_hand_off_open_fails_when_the_tab_cannot_be_brought_forward(tmp_path):
    with FakeStreamBrowser(activate_status=500) as browser:
        r = open_the_page(tmp_path, browser)
    assert r.returncode != 0 and "json/activate" in r.stderr, r


def test_hand_off_opens_the_page_before_asking_and_never_clicks_aktivieren():
    raw = section("Output")
    step = " ".join(
        raw[raw.index("9. **Hand-off.**") : raw.index("10. **Archive**")].split()
    )
    assert step.index("/json/new?") < step.index("Aktivieren")
    assert 'clicks "Aktivieren" himself' in step
    assert "never" in step.lower() and "/json/activate/" in step


# ---- § Inputs: a collaboration's title (#2168) ----


def test_a_collaboration_asks_whether_the_title_gets_a_with_co_author():
    inputs = " ".join(section("Inputs").split())
    assert "another person besides Chris" in inputs
    assert "(with <co-author>)" in inputs
    assert "yes/no" in inputs and "the proposed title" in inputs
    # after the rules are confirmed, before the Notes question
    assert inputs.index("(with <co-author>)") < inputs.index("3. **Notes**")
    assert inputs.index("show the rules for the user to correct") < inputs.index(
        "(with <co-author>)"
    )


def test_the_posted_title_is_the_one_chris_answered_for_a_collaboration():
    step5 = section("Output").split("\n5. ")[1].split("\n6. ")[0]
    assert "(with <co-author>)" in " ".join(step5.split())
