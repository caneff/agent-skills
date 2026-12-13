"""The Gemini usage reader: `gemini-usage-gate.py`'s `--percent` and `--refresh`, and the
`reading()` and `live_windows()` fresh-eyes loads, over the `agy -p /usage` reading the status
line's cache holds.

Every run gets `HOME` set to its temporary directory, so the real cache never reaches a test.

Seam: the script's command line — stdout line and exit status — and, for `reading()`, the module
loaded in this process, against a cache file under a temporary `HOME`, with a stub `agy` the first
thing on `PATH`.
"""

import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import fixture_identity

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from gemini_usage_fixtures import (
    CACHE_REL,
    DAY,
    EPOCH_ZERO,
    bucket,
    buckets,
    cache,
    install_agy,
    reply,
    stamp,
    write_agy_token,
)

GATE = str(HERE / "gemini-usage-gate.py")


@pytest.fixture
def newdir(tmp_path_factory):
    return lambda: tmp_path_factory.mktemp("d")


def put_cache(home, content):
    path = Path(home) / CACHE_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content if isinstance(content, str) else json.dumps(content))
    return path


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


def test_a_fresh_cache_gives_its_weekly_reading(monkeypatch, tmp_path):
    resets = time.time() + 2 * DAY
    live_home(monkeypatch, tmp_path)
    put_cache(tmp_path, cache(44, resets=resets))
    pct, reset = gate_module().reading()
    assert (pct, int(reset)) == (44, int(resets))


def stale():
    return cache(5, fetched=time.time() - 3600)


# The percent is `1 - remaining_fraction` of `gemini-weekly`; the 5-hour bucket does not move it.
def test_weekly_governs_not_the_five_hour_bucket(monkeypatch, tmp_path):
    live_home(monkeypatch, tmp_path)
    put_cache(tmp_path, cache(10, five_hour=100))
    assert gate_module().reading()[0] == 10


# The reader reads `gemini-weekly` alone: a 5-hour bucket with no reading (an idle window reads
# 1970) neither blanks the reading nor sends it to `agy`.
@pytest.mark.parametrize(
    "make",
    [
        pytest.param(lambda: cache(items=buckets()[:1]), id="no five-hour bucket"),
        pytest.param(
            lambda: broken(1, remaining_fraction=None), id="no five-hour fraction"
        ),
        pytest.param(
            lambda: broken(1, reset_time=EPOCH_ZERO), id="1970 five-hour reset"
        ),
    ],
)
def test_a_five_hour_bucket_with_no_reading_still_reads(monkeypatch, tmp_path, make):
    live_home(monkeypatch, tmp_path)
    put_cache(tmp_path, make())
    assert gate_module().reading() is not None
    assert not (tmp_path / "agy-called").exists(), "a fresh weekly reading needs no refresh"


# Q15 (spec #2241): `agy` reports a week nothing has drawn on as a fraction of exactly 1 with a
# 1970 reset. That pair is 0% used, not "no reading"; a 1970 reset beside any other fraction stays
# unknown (`test_absent_or_malformed_cache_is_unknown`, "1970 reset", at 5% used).
def unused_week():
    return [bucket("gemini-weekly", 0, EPOCH_ZERO), bucket("gemini-5h", 0, EPOCH_ZERO)]


def test_an_unused_week_in_the_cache_reads_zero(monkeypatch, tmp_path):
    live_home(monkeypatch, tmp_path)
    put_cache(tmp_path, cache(items=unused_week()))
    assert gate_module().reading() == (0, 0)


def test_an_unused_week_read_live_reads_zero_and_is_cached(monkeypatch, tmp_path):
    live_home(monkeypatch, tmp_path, live=reply(unused_week()))
    path = put_cache(tmp_path, stale())
    assert gate_module().reading() == (0, 0)
    after = json.loads(path.read_text())
    assert after["buckets"]["gemini-weekly"]["reset_time"] == EPOCH_ZERO, after


def test_percent_of_an_unused_week_is_zero_at_epoch_zero(newdir):
    status, out, _ = run_live(newdir, cache(10), reply(unused_week()), "--percent")
    assert (status, out) == (0, "0 0\n"), out


@pytest.mark.parametrize("pct", [1, 50, 100], ids=["99% left", "50% left", "none left"])
def test_a_1970_reset_beside_any_other_fraction_is_unknown(monkeypatch, tmp_path, pct):
    live_home(monkeypatch, tmp_path)  # `agy` exits 1, so only the cache could answer
    items = [bucket("gemini-weekly", pct, EPOCH_ZERO), bucket("gemini-5h", 0)]
    put_cache(tmp_path, cache(items=items))
    assert gate_module().reading() is None


def broken(index, **changes):
    """A fresh cache whose bucket `index` (0 weekly, 1 five-hour) has `changes`; None drops the key."""
    items = buckets()
    for key, value in changes.items():
        if value is None:
            del items[index][key]
        else:
            items[index][key] = value
    return cache(items=items)


# Absent or malformed is never headroom.
@pytest.mark.parametrize(
    "make",
    [
        pytest.param(lambda: None, id="no cache"),
        pytest.param(stale, id="stale cache"),
        pytest.param(lambda: "not json", id="corrupt cache"),
        pytest.param(lambda: "[]", id="list cache"),
        pytest.param(lambda: "5", id="scalar cache"),
        pytest.param(lambda: {"fetchedAt": time.time()}, id="no buckets"),
        pytest.param(lambda: cache(items=buckets()[1:]), id="no weekly bucket"),
        pytest.param(
            lambda: broken(0, remaining_fraction=None), id="no weekly fraction"
        ),
        pytest.param(lambda: broken(0, remaining_fraction="1"), id="string fraction"),
        pytest.param(lambda: broken(0, remaining_fraction=True), id="bool fraction"),
        pytest.param(
            lambda: broken(0, remaining_fraction=float("nan")), id="NaN fraction"
        ),
        pytest.param(lambda: broken(0, remaining_fraction=1.5), id="fraction over 1"),
        pytest.param(
            lambda: broken(0, remaining_fraction=-0.1), id="negative fraction"
        ),
        pytest.param(lambda: broken(0, reset_time=None), id="no reset time"),
        pytest.param(lambda: broken(0, reset_time=EPOCH_ZERO), id="1970 reset"),
        pytest.param(lambda: broken(0, reset_time="soon"), id="unparsable reset"),
        pytest.param(
            lambda: broken(0, reset_time="2999-01-01T00:00:00"), id="reset with no zone"
        ),
        pytest.param(
            lambda: cache(100, resets=time.time() - 60), id="rolled-over window"
        ),
        pytest.param(
            lambda: json.dumps(cache()).replace(
                '"fetchedAt": ', '"fetchedAt": NaN, "x": '
            ),
            id="NaN fetch time",
        ),
    ],
)
def test_absent_or_malformed_cache_is_unknown(monkeypatch, tmp_path, make):
    live_home(monkeypatch, tmp_path)  # `agy` exits 1, so only the cache could answer
    content = make()
    if content is not None:
        put_cache(tmp_path, content)
    assert gate_module().reading() is None


# A stale cache is refreshed from `agy`, and the refreshed reading — not the stale one — answers.
# The stale cache says 5%; `agy` says 100%.
def test_a_stale_cache_is_read_live(monkeypatch, tmp_path):
    live_home(monkeypatch, tmp_path, live=reply(buckets(100)))
    path = put_cache(tmp_path, stale())
    assert gate_module().reading()[0] == 100
    after = json.loads(path.read_text())
    assert after["buckets"]["gemini-weekly"]["remaining_fraction"] == 0, after
    assert time.time() - after["fetchedAt"] < 60, f"fetchedAt not renewed: {after}"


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


@pytest.mark.parametrize(
    "live",
    [
        pytest.param(None, id="agy fails"),
        pytest.param("not json", id="agy prints no JSON"),
        pytest.param({"status": "ERROR", "error": "quota reached"}, id="error reply"),
        pytest.param(
            dict(reply(buckets(5)), status="ERROR"), id="error status beside a reading"
        ),
        pytest.param(reply([]), id="empty group"),
        pytest.param(
            reply([bucket("gemini-weekly", 5, EPOCH_ZERO), bucket("gemini-5h", 0)]),
            id="1970 reset",
        ),
    ],
)
def test_a_stale_cache_with_no_live_reading_is_unknown_and_left_alone(
    monkeypatch, tmp_path, live
):
    live_home(monkeypatch, tmp_path, live=live)
    before = stale()
    path = put_cache(tmp_path, before)
    assert gate_module().reading() is None
    assert (tmp_path / "agy-called").exists(), "the live read missed the stub"
    after = json.loads(path.read_text())
    assert after == before, f"a failed refresh must leave the cache alone: {after}"


def test_a_fresh_cache_never_calls_agy(monkeypatch, tmp_path):
    live_home(monkeypatch, tmp_path)
    put_cache(tmp_path, cache(5))
    assert gate_module().reading()[0] == 5
    assert not (tmp_path / "agy-called").exists()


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
    assert status == 30 and "unsupported combination" in out and calls == []


def test_a_fresh_cache_answers_even_without_a_login(monkeypatch, tmp_path):
    live_home(monkeypatch, tmp_path, login=False)
    put_cache(tmp_path, cache(5))
    assert gate_module().reading()[0] == 5
    assert not (tmp_path / "agy-called").exists()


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


# A failed live reading says which failure it was (#2298): the run budget's refusal lists these.
def gate_module():
    spec = importlib.util.spec_from_file_location("gemini_gate", GATE)
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    return gate


def live_home(monkeypatch, d, live=None, agy="fake", login=True):
    """This process pointed at a temporary HOME under `d` whose only `agy` is `agy`: "fake" (it
    answers `live`, and fails with exit 1 when `live` is None), None for no `agy`, or a script."""
    d.mkdir(exist_ok=True)
    bindir = d / "bin"
    bindir.mkdir(exist_ok=True)
    (bindir / "agy").unlink(missing_ok=True)
    if agy == "fake":
        install_agy(bindir)
    elif agy is not None:
        (bindir / "agy").write_text(agy)
        (bindir / "agy").chmod(0o755)
    if login:
        write_agy_token(d)
    monkeypatch.setenv("HOME", str(d))
    monkeypatch.setenv("PATH", str(bindir))
    monkeypatch.delenv("FAKE_AGY", raising=False)
    if live is not None:
        monkeypatch.setenv(
            "FAKE_AGY", live if isinstance(live, str) else json.dumps(live)
        )


EXPIRED = bucket("gemini-weekly", 5, "2020-01-01T00:00:00Z")
FAILURES = {
    "launch error": ({"agy": None}, "cannot launch `agy`: [Errno 2]"),
    "refused launch": ({"login": False}, "launch refused: agy not logged in"),
    "timeout": ({"agy": "#!/bin/sh\nexec /bin/sleep 30\n"}, "timed out after 0.5s"),
    "non-zero exit": ({}, "`agy -p /usage` exited 1"),
    "non-SUCCESS": ({"live": {"status": "ERROR"}}, "replied with status 'ERROR'"),
    "unparseable": ({"live": "not json"}, "unparseable reply"),
    "no weekly bucket": (
        {"live": reply([bucket("gemini-5h", 0)])},
        "no gemini-weekly bucket",
    ),
    "expired weekly bucket": (
        {"live": reply([EXPIRED])},
        "no current reading in gemini-weekly: remaining_fraction 0.95, "
        "reset_time '2020-01-01T00:00:00Z'",
    ),
}


def failure_of(gate, call):
    with pytest.raises(gate.agy_session().UsageUnread) as caught:
        call()
    return str(caught.value)


@pytest.mark.parametrize("case", FAILURES)
def test_live_reading_names_its_failure(monkeypatch, tmp_path, case):
    setup, want = FAILURES[case]
    live_home(monkeypatch, tmp_path, **setup)
    gate = gate_module()
    gate.AGY_TIMEOUT = 0.5 if case == "timeout" else 30
    for call in (lambda: gate.reading(live_only=True), gate.live_windows):
        why = failure_of(gate, call)
        assert want in why, f"{case}: {why!r}"
        others = [text for name, (_, text) in FAILURES.items() if name != case]
        assert not [t for t in others if t in why], f"{case} reads as another: {why!r}"


def test_cached_path_stays_none_on_a_failed_reading(monkeypatch, tmp_path):
    live_home(monkeypatch, tmp_path)  # `agy` exits 1
    gate = gate_module()
    assert gate.reading() is None, "missing cache"
    put_cache(tmp_path, cache(10, fetched=time.time() - DAY))
    assert gate.reading() is None, "stale cache"


def test_three_failed_readings_are_named_in_the_unmetered_refusal(
    monkeypatch, tmp_path
):
    gate = gate_module()
    session = gate.agy_session()
    budget = session.Budget(
        15, (7.0, time.time() + DAY), lambda: gate.reading(live_only=True), 0
    )
    cases = ["non-zero exit", "unparseable", "no weekly bucket"]
    refusals = []
    for k, case in enumerate(cases):
        live_home(monkeypatch, tmp_path / str(k), **FAILURES[case][0])
        refusals.append(budget.take())
    assert refusals[:2] == [None, None], refusals
    assert isinstance(refusals[2], session.Unmetered), refusals
    text = str(refusals[2])
    at = [text.find(FAILURES[case][1]) for case in cases]
    assert -1 not in at and at == sorted(at), text
    assert "no reading" not in text, text


def test_refresh_names_why_the_live_reading_failed(newdir):
    status, out = run(newdir, None, "--refresh")
    assert_gate((status, out), 30, "`agy -p /usage` exited 1")
