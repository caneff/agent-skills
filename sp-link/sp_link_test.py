"""The command in sp-link/SKILL.md, run against a fake sudokupad_render.

The codec (sudokupad_render) is not installed in this repo's test env, and a
real `shorten` makes a public record, so the fake stands in for both. Under
test is the command's own logic: what it mints, checks and prints.
Blind to: sudokupad.app and the real codec.
"""

import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).parent / "SKILL.md"
UV = "uv run --directory ~/src/sudokupad-render python"

FAKE_CODEC = """
import io, os, urllib.parse, urllib.request

BASE_URL = "https://sudokupad.app/"


def encoded_string(src):
    if "://" in src:
        return urllib.parse.urlsplit(src).path.lstrip("/")
    return src


def dump_scl(puzzle):
    return "scl" + puzzle["puzzle"]


def shorten(scl):
    with open(os.environ["MINTED"], "a") as f:
        f.write(scl + "\\n")
    return os.environ.get("SHORT", "abc123")


def fetch(url):
    short = os.environ.get("SHORT", "abc123")
    assert url == BASE_URL + "api/puzzle/" + short, url
    with open(os.environ["MINTED"]) as f:
        stored = f.read().split()[-1]
    if os.environ.get("MANGLE"):
        stored += "-other"
    return io.BytesIO(stored.encode())


urllib.request.urlopen = fetch


def load(src):
    src = urllib.parse.unquote(src)
    return {"puzzle": src.removeprefix("scl").removeprefix("fpuz")}
"""


@pytest.fixture
def run(tmp_path):
    """Run the skill's command on `link`: the process and what was minted."""
    package = tmp_path / "sudokupad_render"
    package.mkdir()
    (package / "__init__.py").write_text("")
    (package / "codec.py").write_text(FAKE_CODEC)
    minted = tmp_path / "minted"

    def go(link, **env):
        [block] = re.findall(
            r"```\n(" + re.escape(UV) + r".*?)\n```", SKILL.read_text(), re.S
        )
        assert block.count("'<link-or-file>'") == 1
        command = block.replace(UV, shlex.quote(sys.executable)).replace(
            "'<link-or-file>'", shlex.quote(link)
        )
        result = subprocess.run(
            ["bash", "-c", command],
            capture_output=True,
            text=True,
            env={"PYTHONPATH": str(tmp_path), "MINTED": str(minted), **env},
        )
        return result, minted.read_text().split() if minted.exists() else []

    return go


def test_a_long_link_becomes_a_bare_short_url(run):
    result, minted = run("https://sudokupad.app/sclABC+/=")

    assert result.returncode == 0, result.stderr
    assert result.stdout == "https://sudokupad.app/abc123\n"
    assert minted == ["sclABC+/="]


def test_an_id_that_looks_like_a_payload_is_still_fetched(run):
    result, _ = run("sclABC", SHORT="sclq1")

    assert result.returncode == 0, result.stderr
    assert result.stdout == "https://sudokupad.app/sclq1\n"


def test_a_percent_encoded_link_is_minted_decoded(run):
    result, minted = run("https://sudokupad.app/sclABC%2B%2F%3D")

    assert result.returncode == 0, result.stderr
    assert minted == ["sclABC+/="]


def test_a_short_link_that_loads_another_puzzle_is_not_handed_over(run):
    result, _ = run("sclABC", MANGLE="1")

    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr.startswith("abc123 loads back a different puzzle")


def test_a_payload_that_is_not_scl_is_minted_as_scl(run):
    result, minted = run("https://sudokupad.app/fpuzABC")

    assert result.returncode == 0, result.stderr
    assert result.stdout == "https://sudokupad.app/abc123\n"
    assert minted == ["sclABC"]


def test_setting_queries_are_carried_to_the_short_url(run):
    result, _ = run("https://sudokupad.app/sclABC?setting-nogrid=1&utm=x")

    assert result.returncode == 0, result.stderr
    assert result.stdout == "https://sudokupad.app/abc123?setting-nogrid=1\n"
