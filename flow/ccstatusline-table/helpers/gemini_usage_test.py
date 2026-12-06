"""gemini-usage.py: the cell and the cache, run as a process with `HOME` a temp dir and a stub
`agy` first on `PATH`. A render only reads the cache: it never calls `agy` and starts no process,
since a real `agy` with no login opens a sign-in page."""

import importlib.util
import io
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "implement"))
from gemini_usage_fixtures import (
    CACHE_REL,
    DAY,
    EPOCH_ZERO,
    bucket,
    cache,
    install_agy,
    reply,
    write_agy_token,
)

HELPER = HERE / "gemini-usage.py"
GATE = HERE.parents[2] / "implement" / "gemini-usage-gate.py"


@pytest.fixture
def home(tmp_path):
    (tmp_path / "bin").mkdir()
    install_agy(tmp_path / "bin")
    write_agy_token(tmp_path)  # signed in, unless a test says otherwise
    return tmp_path


def put(home, content):
    path = home / CACHE_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content if isinstance(content, str) else json.dumps(content))
    return path


def run(home):
    """The cell the helper prints; fails if the render reached the `agy` stub."""
    p = subprocess.run(
        [sys.executable, str(HELPER)],
        input="{}",
        env={"HOME": str(home), "PATH": str(home / "bin")},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert p.returncode == 0, p.stderr
    assert not (home / "agy-called").exists(), "a render called agy"
    return p.stdout


def fresh():
    now = time.time()
    return cache(12, resets=now + 6 * DAY + 600, five_hour=3)


def test_cell_shows_five_hour_weekly_and_time_to_weekly_reset(home):
    put(home, fresh())
    assert run(home) == "5h 3% · 7d 12% 6d"


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(None, id="no cache"),
        pytest.param("not json", id="corrupt cache"),
        pytest.param(cache(5, fetched=time.time() - 3600), id="stale cache"),
    ],
)
def test_no_reading_is_an_unknown_marker_never_a_percentage(home, content):
    if content is not None:
        put(home, content)
    assert run(home) == "?"


@pytest.mark.parametrize(
    "raw",
    [None, "{}", '{"token": {"refresh_token": ""}}', "not json"],
    ids=["no token file", "no token", "empty refresh token", "unreadable"],
)
def test_no_fresh_reading_and_no_refresh_token_is_login_and_starts_no_agy(home, raw):
    """`run` also fails the test if the render reached the recording `agy` stub."""
    path = home / ".gemini/antigravity-cli/antigravity-oauth-token"
    if raw is None:
        path.unlink()
    else:
        path.write_text(raw)
    assert run(home) == "login"


def test_a_fresh_cache_shows_its_reading_whatever_the_token_says(home):
    (home / ".gemini/antigravity-cli/antigravity-oauth-token").unlink()
    put(home, fresh())
    assert run(home) == "5h 3% · 7d 12% 6d"


def test_one_unreadable_window_is_marked_beside_the_other(home):
    put(
        home,
        cache(
            items=[
                bucket("gemini-weekly", 12, time.time() + 6 * DAY + 600),
                bucket("gemini-5h", 2, EPOCH_ZERO),
            ]
        ),
    )
    assert run(home) == "5h ? · 7d 12% 6d"


def test_unused_windows_show_zero_and_no_countdown(home):
    """Q15: a fraction of exactly 1 with a 1970 reset is a window nothing has drawn on."""
    put(
        home,
        cache(
            items=[
                bucket("gemini-weekly", 0, EPOCH_ZERO),
                bucket("gemini-5h", 0, EPOCH_ZERO),
            ]
        ),
    )
    assert run(home) == "5h 0% · 7d 0%"


def test_the_cell_shows_the_reading_a_gate_run_cached(home):
    """The cell's only writer is the usage gate: with no cache, one gate run reads `agy` and
    the next render shows that reading without calling `agy` itself."""
    now = time.time()
    live = reply(
        [
            bucket("gemini-weekly", 12, now + 6 * DAY + 600),
            bucket("gemini-5h", 3, now + 3 * 3600),
        ]
    )
    gate = subprocess.run(
        [sys.executable, str(GATE)],
        env={
            "HOME": str(home),
            "PATH": str(home / "bin"),
            "FAKE_AGY": json.dumps(live),
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert gate.returncode == 0, gate.stdout + gate.stderr
    (home / "agy-called").unlink()  # the gate's own read; `run` checks the render's
    assert run(home) == "5h 3% · 7d 12% 6d"


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(None, id="no cache"),
        pytest.param(cache(5, fetched=time.time() - 3600), id="stale cache"),
        pytest.param(cache(items=[]), id="no buckets"),
        pytest.param(cache(5), id="fresh cache"),
    ],
)
def test_a_render_starts_no_process(tmp_path, monkeypatch, capsys, content):
    """In-process with `subprocess.Popen` recorded and refused, so a refresh spawned by a render
    fails here without ever reaching an `agy`, stubbed or real."""
    spec = importlib.util.spec_from_file_location("gemini_usage", HELPER)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    helper.CACHE_PATH = tmp_path / "gemini-usage.json"
    if content is not None:
        helper.CACHE_PATH.write_text(json.dumps(content))
    spawned = []

    def refuse(argv, *args, **kwargs):
        spawned.append(argv)
        raise OSError("a render may start no process")

    monkeypatch.setattr(subprocess, "Popen", refuse)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.setattr(sys, "stdin", type("S", (), {"buffer": io.BytesIO(b"{}")})())
    helper.main()
    assert capsys.readouterr().out and spawned == [], spawned
