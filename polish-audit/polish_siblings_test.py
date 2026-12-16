"""`polish.py siblings <repo> <root>`: the siblings lens's file list (#2889)."""

import subprocess
import sys

import polish_testlib as lib

# twitch-rules-scroller's shipped pages and modules: the ticket's twelve and the
# userscripts and pages listed before it.
SHIPPED = [
    "alert-page.mjs",
    "alert.html",
    "app.js",
    "caption-page.mjs",
    "caption.html",
    "chat-page.mjs",
    "chat.html",
    "control.html",
    "focus-hand-back.mjs",
    "headset-panel.mjs",
    "index.html",
    "khinsider-media.stub.user.js",
    "khinsider-media.user.js",
    "layout/sticker/notes_sticker.html",
    "layout/sticker/rainwave_banner.html",
    "layout/sticker/timer_banner.html",
    "levels-panel.mjs",
    "output.html",
    "questions-panel.mjs",
    "station-picker.mjs",
    "sudokupad-sync.stub.user.js",
    "sudokupad-sync.user.js",
    "userscripts-panel.mjs",
]

NOT_SIBLINGS = [
    "alert-page.test.mjs",
    "focus-hand-back.test.mjs",
    "headset-panel.test.mjs",
    "station-picker.test.mjs",
    "sudokupad-sync.e2e.stub.user.js",
    "e2e-goldens/index.html",
    "server.mjs",
]


def _checkout(tmp_path, names):
    root = tmp_path / "checkout"
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x\n")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    return str(root)


def _siblings(repo, root):
    return subprocess.run(
        [sys.executable, str(lib.HERE / "polish.py"), "siblings", repo, root],
        capture_output=True,
        text=True,
    )


def test_twitch_siblings_are_the_shipped_pages_and_modules_and_no_test_file(tmp_path):
    root = _checkout(tmp_path, SHIPPED + NOT_SIBLINGS)
    out = _siblings("twitch-rules-scroller", root)
    assert out.returncode == 0, out.stderr
    assert out.stdout.splitlines() == SHIPPED


def test_a_checkout_where_nothing_matches_is_an_error_not_an_empty_list(tmp_path):
    out = _siblings("twitch-rules-scroller", _checkout(tmp_path, ["README.md"]))
    assert out.returncode == 1
    assert "no sibling file" in out.stderr


def test_a_root_that_is_no_git_checkout_is_an_error(tmp_path):
    out = _siblings("twitch-rules-scroller", str(tmp_path))
    assert out.returncode == 2
    assert "git ls-files failed" in out.stderr


def test_a_repo_with_no_sibling_entry_is_an_error(tmp_path):
    out = _siblings("not-a-polish-repo", _checkout(tmp_path, ["a.user.js"]))
    assert out.returncode == 1
    assert "no sibling list for not-a-polish-repo" in out.stderr
