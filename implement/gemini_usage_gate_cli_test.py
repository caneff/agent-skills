"""The Gemini usage reader's command line: `gemini-usage-gate.py`'s `--percent` and `--refresh`.
Its `reading()` and `live_windows()` are `gemini_usage_gate_test.py`.

Every run gets `HOME` set to its temporary directory, so the real cache never reaches a test.

Seam: the script's command line — stdout line and exit status — against a cache file under a
temporary `HOME`, with a stub `agy` the only thing on `PATH`.
"""

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from gemini_usage_fixtures import (
    CACHE_REL,
    DAY,
    buckets,
    cache,
    install_agy,
    put_cache,
    reply,
    stamp,
    unused_week,
    write_agy_token,
)

GATE = str(HERE / "gemini-usage-gate.py")


@pytest.fixture
def newdir(tmp_path_factory):
    return lambda: tmp_path_factory.mktemp("d")


def run(newdir, cache, *args):
    """(exit status, stdout) with `cache` (a dict, a str, or None) as the cache file and a stub
    `agy`, the only thing on `PATH`, that fails."""
    d = newdir()
    if cache is not None:
        put_cache(d, cache)
    bindir = d / "bin"
    bindir.mkdir()
    install_agy(bindir)
    write_agy_token(d)
    env = {"HOME": str(d), "PATH": str(bindir)}
    p = subprocess.run(
        [sys.executable, GATE, *args], env=env, capture_output=True, text=True
    )
    return p.returncode, p.stdout


def run_live(newdir, stale_cache, live, *args):
    """A stale cache with a stub `agy` answering `live` (a reply, a str, or None: it fails).

    Returns (exit status, stdout, the cache file's content after the run)."""
    d = newdir()
    path = put_cache(d, stale_cache)
    bindir = d / "bin"
    bindir.mkdir()
    install_agy(bindir)
    write_agy_token(d)
    env = {"HOME": str(d), "PATH": str(bindir)}
    if live is not None:
        env["FAKE_AGY"] = live if isinstance(live, str) else json.dumps(live)
    p = subprocess.run(
        [sys.executable, GATE, *args], env=env, capture_output=True, text=True
    )
    assert (d / "agy-called").exists(), f"the live read missed the stub: {p.stdout!r}"
    return p.returncode, p.stdout, json.loads(path.read_text())


def assert_gate(got, want_status, want_text=None):
    status, out = got
    assert status == want_status, f"exit {status}, want {want_status}: {out!r}"
    if want_text:
        assert want_text in out, f"{want_text!r} not in {out!r}"


def test_percent_of_an_unused_week_is_zero_at_epoch_zero(newdir):
    status, out, _ = run_live(newdir, cache(10), reply(unused_week()), "--percent")
    assert (status, out) == (0, "0 0\n"), out


def test_the_live_read_starts_agy_without_herdr_variables(newdir):
    d = newdir()
    bindir = d / "bin"
    bindir.mkdir()
    install_agy(bindir)
    write_agy_token(d)
    env = {"HOME": str(d), "PATH": str(bindir), "HERDR_PANE_ID": "w1:p1"}
    env["FAKE_AGY"] = json.dumps(reply(buckets(5)))
    subprocess.run([sys.executable, GATE, "--percent"], env=env, capture_output=True)
    assert json.loads((d / "agy-herdr").read_text()) == []


# `--percent` prints the weekly percentage and reset time from a live read, never the cache: a
# cached 10% must not stand in for the 12% the pass just spent.
def test_percent_reads_live_not_the_cache(newdir):
    reset = int(time.time() + 4 * DAY)
    items = buckets(resets=stamp(reset))
    items[0]["remaining_fraction"] = 0.875
    status, out, _ = run_live(newdir, cache(10), reply(items), "--percent")
    assert (status, out) == (0, f"12.5 {reset}\n"), (status, out)


# A fresh-looking cache with no live answer is unknown, never the cached number.
def test_percent_fresh_cache_without_live_answer_is_unknown(newdir):
    status, out, _ = run_live(newdir, cache(10), None, "--percent")
    assert (status, out) == (30, "unknown\n"), (status, out)


def test_percent_rolled_over_live_window_is_unknown(newdir):
    live = reply(buckets(5, resets=time.time() - 60))
    assert run_live(newdir, cache(10), live, "--percent")[:2] == (30, "unknown\n")


def test_percent_with_no_cache_and_a_failing_agy_is_unknown(newdir):
    assert run(newdir, None, "--percent") == (30, "unknown\n")


# An unreadable reading keeps stdout's `unknown` and says why on stderr.
def test_percent_names_the_cause_on_stderr_and_keeps_stdout(newdir):
    d = newdir()
    # A copy of the gate with no helper beside it: the helper load raises FileNotFoundError.
    (d / "implement").mkdir()
    gate = d / "implement" / "gemini-usage-gate.py"
    gate.write_text(Path(GATE).read_text())
    p = subprocess.run(
        [sys.executable, str(gate), "--percent"],
        env={"HOME": str(d), "PATH": "/nonexistent"},
        capture_output=True,
        text=True,
    )
    assert (p.returncode, p.stdout) == (30, "unknown\n"), (
        p.returncode,
        p.stdout,
        p.stderr,
    )
    assert "gemini usage unknown: FileNotFoundError:" in p.stderr, p.stderr


# Anything but `--percent` or `--refresh` alone is unknown (30) with a usage line. The launch
# modes went with the Gemini pass (#2582): a bare call, `--audit` and `--base`/`--tickets` are
# refused, never read as a launch.
@pytest.mark.parametrize(
    "bad",
    [
        [],
        ["--audit"],
        ["--base", "main", "--tickets", "1"],
        ["--bogus"],
        ["--help"],
        ["-h"],
        ["--perc"],
        ["stray"],
        ["--percent", "--refresh"],
        ["--percent", "--percent"],
        ["--refresh", "stray"],
    ],
    ids=lambda bad: " ".join(bad) or "no arguments",
)
def test_anything_but_one_reading_mode_is_unknown_with_usage(newdir, bad):
    status, out = run(newdir, cache(5), *bad)
    assert status == 30 and out.startswith("usage: gemini-usage-gate.py"), (
        bad,
        status,
        out,
    )


# --- No launch without a login (#2252) -----------------------------------------------------------

NOT_LOGGED_IN = "agy not logged in: no refresh token in ~/.gemini/antigravity-cli/antigravity-oauth-token"


def run_login(newdir, token, *args, live=None):
    """(exit status, stdout, calls, the cache path) of one gate run under a temporary HOME holding a
    recording stub `agy`, with a token file when `token` (the refresh token text, or None for no
    file)."""
    d = newdir()
    bindir = d / "bin"
    bindir.mkdir()
    install_agy(bindir)
    if token is not None:
        write_agy_token(d, token)
    env = {"HOME": str(d), "PATH": str(bindir)}
    env["FAKE_AGY"] = json.dumps(reply(buckets(weekly=12)) if live is None else live)
    p = subprocess.run(
        [sys.executable, GATE, *args], env=env, capture_output=True, text=True
    )
    called = d / "agy-called"
    calls = called.read_text().splitlines() if called.exists() else []
    return p.returncode, p.stdout, calls, d / CACHE_REL


def test_refresh_without_a_login_starts_no_agy_and_says_why(newdir):
    status, out, calls, cache_path = run_login(newdir, None, "--refresh")
    assert (status, out, calls) == (30, NOT_LOGGED_IN + "\n", [])
    assert not cache_path.exists()


def test_refresh_with_an_empty_refresh_token_starts_no_agy(newdir):
    status, out, calls, _ = run_login(newdir, "", "--refresh")
    assert (status, out, calls) == (30, NOT_LOGGED_IN + "\n", [])


def test_refresh_with_a_login_makes_one_usage_call_and_writes_the_cache(newdir):
    status, out, calls, cache_path = run_login(newdir, "r-token", "--refresh")
    assert (status, out) == (0, "gemini usage cache refreshed\n")
    assert len(calls) == 1 and json.loads(calls[0])[:2] == ["-p", "/usage"], calls
    written = json.loads(cache_path.read_text())
    assert written["buckets"]["gemini-weekly"]["remaining_fraction"] == 0.88


def test_a_refresh_agy_cannot_answer_is_30_and_leaves_the_cache_alone(newdir):
    status, out, calls, cache_path = run_login(
        newdir, "r", "--refresh", live={"status": "ERROR"}
    )
    assert status == 30 and "no fresh weekly reading" in out, out
    assert len(calls) == 1 and not cache_path.exists()


def test_a_refresh_whose_cache_write_failed_is_30_even_beside_an_older_cache(newdir):
    """An older cache under the 30-minute TTL would read as fresh: the write itself is checked."""
    d = newdir()
    older = put_cache(d, cache(5, fetched=time.time() - 900))
    older.parent.chmod(
        0o500
    )  # the directory takes no new file, so the atomic write fails
    try:
        bindir = d / "bin"
        bindir.mkdir()
        install_agy(bindir)
        write_agy_token(d)
        p = subprocess.run(
            [sys.executable, GATE, "--refresh"],
            env={
                "HOME": str(d),
                "PATH": str(bindir),
                "FAKE_AGY": json.dumps(reply(buckets())),
            },
            capture_output=True,
            text=True,
        )
    finally:
        older.parent.chmod(0o700)
    assert (p.returncode, "was not written" in p.stdout) == (30, True), p.stdout


def test_refresh_takes_no_other_flag(newdir):
    status, out, calls, _ = run_login(newdir, "r", "--refresh", "--percent")
    assert (
        status == 30
        and "give exactly one of --percent and --refresh" in out
        and calls == []
    )


def test_the_gates_agy_runs_with_browser_stubs_first_on_path(newdir):
    d = newdir()
    bindir = d / "bin"
    bindir.mkdir()
    agy = bindir / "agy"
    agy.write_text(
        f"#!{sys.executable}\nimport os, json, subprocess\n"
        "first = os.environ['PATH'].split(os.pathsep)[0]\n"
        "rc = subprocess.run([os.path.join(first, 'xdg-open'), 'u']).returncode\n"
        f"open({str(d / 'seen')!r}, 'w').write(json.dumps([first, rc]))\n"
        "raise SystemExit(1)\n"
    )
    agy.chmod(0o755)
    write_agy_token(d)
    subprocess.run(
        [sys.executable, GATE, "--refresh"],
        env={"HOME": str(d), "PATH": str(bindir)},
        capture_output=True,
        text=True,
    )
    first, rc = json.loads((d / "seen").read_text())
    assert (Path(first).name.startswith("agy-stubs-"), rc) == (True, 1), (first, rc)


def test_refresh_names_why_the_live_reading_failed(newdir):
    status, out = run(newdir, None, "--refresh")
    assert_gate((status, out), 30, "`agy -p /usage` exited 1")
