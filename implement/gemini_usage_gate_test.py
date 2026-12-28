import importlib.util
import json
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
import agy_budget
from gemini_usage_fixtures import (
    DAY,
    EPOCH_ZERO,
    bucket,
    buckets,
    cache,
    install_agy,
    put_cache,
    reply,
    unused_week,
    write_agy_token,
)

GATE = str(HERE / "gemini-usage-gate.py")


def stale():
    return cache(5, fetched=time.time() - 3600)


def broken(index, **changes):
    """Buckets whose bucket `index` (0 weekly, 1 five-hour) has `changes`; None drops the key."""
    items = buckets()
    for key, value in changes.items():
        if value is None:
            del items[index][key]
        else:
            items[index][key] = value
    return items


def test_a_live_reading_gives_its_weekly_window(monkeypatch, tmp_path):
    resets = time.time() + 2 * DAY
    live_home(monkeypatch, tmp_path, live=reply(buckets(44, resets=resets)))
    pct, reset = gate_module().reading()
    assert (pct, int(reset)) == (44, int(resets))


def test_a_fresh_cache_is_ignored(monkeypatch, tmp_path):
    live_home(monkeypatch, tmp_path, live=reply(buckets(100)))
    put_cache(tmp_path, cache(5))
    assert gate_module().reading()[0] == 100
    assert (tmp_path / "agy-called").exists(), "the cache answered, not agy"


def test_weekly_governs_not_the_five_hour_bucket(monkeypatch, tmp_path):
    live_home(monkeypatch, tmp_path, live=reply(buckets(10, five_hour=100)))
    assert gate_module().reading()[0] == 10


@pytest.mark.parametrize(
    "items",
    [
        pytest.param(buckets()[:1], id="no five-hour bucket"),
        pytest.param(broken(1, remaining_fraction=None), id="no five-hour fraction"),
        pytest.param(broken(1, reset_time=EPOCH_ZERO), id="1970 five-hour reset"),
    ],
)
def test_a_five_hour_bucket_with_no_reading_still_reads(monkeypatch, tmp_path, items):
    live_home(monkeypatch, tmp_path, live=reply(items))
    assert gate_module().reading() is not None


# `agy` reports a week nothing has drawn on as a fraction of exactly 1 with a
# 1970 reset: 0% used, not "no reading". A 1970 reset beside any other fraction
# stays unknown.
def test_an_unused_week_reads_zero_and_is_cached(monkeypatch, tmp_path):
    live_home(monkeypatch, tmp_path, live=reply(unused_week()))
    path = put_cache(tmp_path, stale())
    assert gate_module().reading() == (0, 0)
    after = json.loads(path.read_text())
    assert after["buckets"]["gemini-weekly"]["reset_time"] == EPOCH_ZERO, after
    assert time.time() - after["fetchedAt"] < 60, f"fetchedAt not renewed: {after}"


@pytest.mark.parametrize("pct", [1, 50, 100], ids=["99% left", "50% left", "none left"])
def test_a_1970_reset_beside_any_other_fraction_raises(monkeypatch, tmp_path, pct):
    items = [bucket("gemini-weekly", pct, EPOCH_ZERO), bucket("gemini-5h", 0)]
    live_home(monkeypatch, tmp_path, live=reply(items))
    gate = gate_module()
    assert "no current reading" in failure_of(gate, gate.reading)


@pytest.mark.parametrize(
    "items",
    [
        pytest.param(buckets()[1:], id="no weekly bucket"),
        pytest.param(broken(0, remaining_fraction=None), id="no weekly fraction"),
        pytest.param(broken(0, remaining_fraction="1"), id="string fraction"),
        pytest.param(broken(0, remaining_fraction=True), id="bool fraction"),
        pytest.param(broken(0, remaining_fraction=float("nan")), id="NaN fraction"),
        pytest.param(broken(0, remaining_fraction=1.5), id="fraction over 1"),
        pytest.param(broken(0, remaining_fraction=-0.1), id="negative fraction"),
        pytest.param(broken(0, reset_time=None), id="no reset time"),
        pytest.param(broken(0, reset_time=EPOCH_ZERO), id="1970 reset"),
        pytest.param(broken(0, reset_time="soon"), id="unparsable reset"),
        pytest.param(
            broken(0, reset_time="2999-01-01T00:00:00"), id="reset with no zone"
        ),
        pytest.param(
            [bucket("gemini-weekly", 0, "2020-01-01T00:00:00Z")], id="rolled over"
        ),
    ],
)
def test_a_malformed_live_reading_raises_and_never_returns_none(
    monkeypatch, tmp_path, items
):
    live_home(monkeypatch, tmp_path, live=reply(items))
    gate = gate_module()
    assert failure_of(gate, gate.reading)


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
    ],
)
def test_a_failed_live_read_raises_and_leaves_the_cache_alone(
    monkeypatch, tmp_path, live
):
    live_home(monkeypatch, tmp_path, live=live)
    before = stale()
    path = put_cache(tmp_path, before)
    gate = gate_module()
    assert failure_of(gate, gate.reading)
    assert (tmp_path / "agy-called").exists(), "the live read missed the stub"
    after = json.loads(path.read_text())
    assert after == before, f"a failed read must leave the cache alone: {after}"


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
    for call in (gate.reading, gate.live_windows):
        why = failure_of(gate, call)
        assert want in why, f"{case}: {why!r}"
        others = [text for name, (_, text) in FAILURES.items() if name != case]
        assert not [t for t in others if t in why], f"{case} reads as another: {why!r}"


def test_three_failed_readings_are_named_in_the_unmetered_refusal(
    monkeypatch, tmp_path
):
    gate = gate_module()
    budget = agy_budget.Budget(15, (7.0, time.time() + DAY), gate.reading, 0)
    cases = ["non-zero exit", "unparseable", "no weekly bucket"]
    refusals = []
    for k, case in enumerate(cases):
        live_home(monkeypatch, tmp_path / str(k), **FAILURES[case][0])
        refusals.append(budget.take())
    assert refusals[:2] == [None, None], refusals
    assert isinstance(refusals[2], agy_budget.Unmetered), refusals
    text = str(refusals[2])
    at = [text.find(FAILURES[case][1]) for case in cases]
    assert -1 not in at and at == sorted(at), text
    assert "no reading" not in text, text
