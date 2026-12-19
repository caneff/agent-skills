"""`polish.py siblings <repo> <root>`: the siblings lens's file list (#2889)."""

import os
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


def _siblings(repo, root, **env):
    return subprocess.run(
        [sys.executable, str(lib.HERE / "polish.py"), "siblings", repo, root],
        capture_output=True,
        text=True,
        env={**os.environ, **env},
    )


def test_twitch_siblings_are_the_shipped_pages_and_modules_and_no_test_file(tmp_path):
    root = _checkout(tmp_path, SHIPPED + NOT_SIBLINGS)
    out = _siblings("twitch-rules-scroller", root)
    assert out.returncode == 0, out.stderr
    assert out.stdout.splitlines() == SHIPPED


def test_an_include_that_matches_no_file_is_an_error_naming_it(tmp_path):
    names = [n for n in SHIPPED if n != "app.js"]
    out = _siblings("twitch-rules-scroller", _checkout(tmp_path, names))
    assert out.returncode == 1
    assert out.stdout == ""
    assert out.stderr.startswith("polish.py siblings: app.js matched no file in ")


def test_a_root_that_is_no_git_checkout_is_an_error(tmp_path):
    out = _siblings("twitch-rules-scroller", str(tmp_path))
    assert out.returncode == 2
    assert out.stderr.startswith("polish.py siblings: git ls-files failed in ")


def test_no_git_to_run_is_the_same_error_as_git_failing(tmp_path):
    out = _siblings("twitch-rules-scroller", str(tmp_path), PATH=str(tmp_path))
    assert out.returncode == 2
    assert out.stderr.startswith("polish.py siblings: git ls-files failed in ")


def test_a_repo_with_no_sibling_entry_is_an_error(tmp_path):
    out = _siblings("not-a-polish-repo", _checkout(tmp_path, ["a.user.js"]))
    assert out.returncode == 1
    assert out.stderr == (
        "polish.py siblings: no sibling list for not-a-polish-repo "
        "in polish-audit/sibling_lists.py\n"
    )


def test_sudokumaker_siblings_reach_nested_example_code_but_no_generated_board(
    tmp_path,
):
    code = ["examples/a/demo/main.js", "examples/a/main.js"]
    generated = [
        "examples/_shared/x.js",
        "examples/a/.golden/old.js",
        "examples/a/PUZZLE_LINK.txt",
        "examples/a/demo/PUZZLE_LINK.txt",
        "examples/a/demo/gen_4x4.json",
        "examples/a/gen_4x4.json",
    ]
    root = _checkout(tmp_path, code + generated)
    out = _siblings("sudokumaker-custom-constraints", root)
    assert out.returncode == 0, out.stderr
    assert out.stdout.splitlines() == code
