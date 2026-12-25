"""#3199: an `agy` sweep pauses for a low five-hour quota and reruns an audit that
`agy` stopped on quota. `sweep._execute_agy` runs with the fake `agy` on PATH, a fake
clock and a fake usage read."""

import json
import os
from pathlib import Path

import agy_half
import agy_quota
import agy_session
import sweep

PACER = agy_quota.QuotaPacer  # the real class, before a test replaces it
HERE = Path(__file__).absolute().parent
HOUR = 3600
T0 = 1_800_000_000


class Clock:
    def __init__(self, on_sleep=lambda: None):
        self.now, self.slept, self.on_sleep = T0, [], on_sleep

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        # a pause that never ends fails here, not by running out of memory
        assert len(self.slept) < 5000 and self.now < T0 + 50 * HOUR, "pause never ended"
        self.on_sleep()
        self.slept.append(seconds)
        self.now += seconds


class Box:
    """A repo, the fake `agy` on PATH under a HOME with a token, and a fake clock."""

    def __init__(self, tmp_path, monkeypatch, **env):
        self.tmp = str(tmp_path / "repo")
        Path(self.tmp).mkdir()
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        (bin_dir / "agy").symlink_to(HERE / "fake_agy_fixture.sh")
        token = Path(os.environ["HOME"], agy_session.TOKEN)
        token.parent.mkdir(parents=True, exist_ok=True)
        token.write_text(json.dumps({"token": {"refresh_token": "r-token"}}))
        self.starts = tmp_path / "starts"
        monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("FAKE_AGY_STARTS", str(self.starts))
        monkeypatch.setenv("FAKE_AGY_COUNTER", str(tmp_path / "counter"))
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        self.said, self.clock = [], Clock(self.on_sleep)
        self.windows = lambda now: ((0.0, T0 + 100 * HOUR), (10.0, T0 + 5 * HOUR))
        self.at_sleep = []

    def on_sleep(self):
        self.at_sleep.append(len(self.starts_seen()))

    def starts_seen(self):
        return self.starts.read_text().splitlines() if self.starts.exists() else []

    def read(self):
        return self.windows(self.clock.now)

    def pacer(self, read=None):
        return PACER(read or self.read, self.clock, self.clock.sleep, self.said.append)

    def sweep(self, names, pacer=None, jobs=1):
        run = sweep.RunDir.create(str(Path(self.tmp, "out")))
        plan = sweep.Plan(to_run=list(names))
        return sweep._execute_agy(self.tmp, plan, run, jobs, 60, pacer or self.pacer())


def low_until_reset(used=80.0):
    """A five-hour window with `used`% drawn, until its reset an hour on."""

    def windows(now):
        if now < T0 + HOUR:
            return (0.0, T0 + 100 * HOUR), (used, T0 + HOUR)
        return (0.0, T0 + 100 * HOUR), (5.0, T0 + 6 * HOUR)

    return windows


def test_a_low_window_pauses_the_next_start_and_resumes_after_the_reset(
    tmp_path, monkeypatch
):
    box = Box(tmp_path, monkeypatch)
    box.windows = low_until_reset(80.0)  # 20% left, under the 25% floor
    assert box.sweep(["dead-code", "mechanism-audit"]) == {}
    assert box.at_sleep and set(box.at_sleep) == {0}  # no start while it slept
    assert sum(box.clock.slept) >= HOUR
    assert len(box.starts_seen()) == 2
    paused = [s for s in box.said if s.startswith("agy paused")]
    assert len(paused) == 1 and "20% of the 5-hour quota left" in paused[0]
    assert "2 audits still to run" in paused[0]
    assert box.said[-1] == "agy resumed"


def test_a_window_at_the_floor_pauses_nothing(tmp_path, monkeypatch):
    box = Box(tmp_path, monkeypatch)
    box.windows = lambda now: ((0.0, T0 + 99 * HOUR), (75.0, T0 + HOUR))  # 25% left
    assert box.sweep(["dead-code"]) == {}
    assert box.clock.slept == [] and box.said == []


def test_an_audit_stopped_on_quota_runs_again_only_after_a_hold(tmp_path, monkeypatch):
    box = Box(tmp_path, monkeypatch, FAKE_AGY_QUOTA_FIRST="1")
    assert box.sweep(["dead-code"]) == {}
    assert len(box.starts_seen()) == 2
    # the window reads healthy, so nothing names a reset: the backoff holds the rerun
    assert box.at_sleep and set(box.at_sleep) == {1}
    assert sum(box.clock.slept) >= agy_quota.STOP_BACKOFF


def test_a_rerun_waits_for_the_reset_the_window_names(tmp_path, monkeypatch):
    box = Box(tmp_path, monkeypatch, FAKE_AGY_QUOTA_FIRST="1")

    def windows(now):  # healthy until the stop, then drawn down until its reset
        if len(box.starts_seen()) and now < T0 + 3 * HOUR:
            return (0.0, T0 + 100 * HOUR), (100.0, T0 + 3 * HOUR)
        return (0.0, T0 + 100 * HOUR), (10.0, T0 + 5 * HOUR)

    box.windows = windows
    assert box.sweep(["dead-code"]) == {}
    assert sum(box.clock.slept) >= 3 * HOUR
    assert box.said[-1] == "agy resumed"


def test_a_failed_read_after_a_quota_stop_still_holds_the_rerun(tmp_path, monkeypatch):
    box = Box(tmp_path, monkeypatch, FAKE_AGY_QUOTA_FIRST="1")

    def broken():
        raise agy_session.UsageUnread("`agy -p /usage` exited 1")

    assert box.sweep(["dead-code"], box.pacer(broken)) == {}
    assert sum(box.clock.slept) >= agy_quota.STOP_BACKOFF
    assert len(box.starts_seen()) == 2


def test_a_third_quota_stop_fails_only_that_audit(tmp_path, monkeypatch):
    box = Box(tmp_path, monkeypatch, FAKE_AGY_QUOTA_FIRST="3")
    failed = box.sweep(["dead-code", "mechanism-audit"])
    assert list(failed) == ["dead-code"]
    assert failed["dead-code"].startswith(agy_half.QUOTA_REASON)
    names = [line.split()[0] for line in box.starts_seen()]
    # the first start is the audit; each rerun resumes its conversation
    assert names == ["/dead-code", "The", "The", "/mechanism-audit"]


def test_a_pause_holds_every_other_start_not_just_the_caller(tmp_path, monkeypatch):
    box = Box(tmp_path, monkeypatch)
    box.windows = low_until_reset(80.0)
    assert box.sweep(["dead-code", "mechanism-audit", "orphan-files"], jobs=3) == {}
    paused = [s for s in box.said if s.startswith("agy paused")]
    assert len(paused) == 1 and set(box.at_sleep) == {0}
    assert len(box.starts_seen()) == 3


def test_a_weekly_quota_out_for_more_than_six_hours_ends_the_sweep_unwaited(
    tmp_path, monkeypatch
):
    box = Box(tmp_path, monkeypatch)
    box.windows = lambda now: ((100.0, T0 + 7 * HOUR), (10.0, T0 + HOUR))
    failed = box.sweep(["dead-code", "mechanism-audit"])
    assert set(failed) == {"dead-code", "mechanism-audit"}
    assert all("weekly quota is out, resets " in why for why in failed.values())
    assert box.starts_seen() == [] and box.clock.slept == []


def test_a_weekly_quota_out_but_back_within_six_hours_is_waited_for(
    tmp_path, monkeypatch
):
    box = Box(tmp_path, monkeypatch)

    def windows(now):
        if now < T0 + 2 * HOUR:
            return (100.0, T0 + 2 * HOUR), (10.0, T0 + HOUR)
        return (0.0, T0 + 100 * HOUR), (10.0, T0 + 5 * HOUR)

    box.windows = windows
    assert box.sweep(["dead-code"]) == {}
    assert sum(box.clock.slept) >= 2 * HOUR and "weekly quota is out" in box.said[0]


def test_a_failed_usage_read_is_said_and_stalls_nothing(tmp_path, monkeypatch):
    box = Box(tmp_path, monkeypatch)

    def broken():
        raise agy_session.UsageUnread("`agy -p /usage` exited 1")

    assert box.sweep(["dead-code"], box.pacer(broken)) == {}
    assert len(box.starts_seen()) == 1 and box.clock.slept == []
    assert "usage read failed" in box.said[0] and "exited 1" in box.said[0]


def test_a_window_with_no_five_hour_reading_is_said_and_starts(tmp_path, monkeypatch):
    box = Box(tmp_path, monkeypatch)
    box.windows = lambda now: ((0.0, T0 + 100 * HOUR), None)
    assert box.sweep(["dead-code"]) == {}
    assert box.clock.slept == [] and len(box.starts_seen()) == 1
    assert "5-hour reading missing" in box.said[0]


def test_the_closing_synthesis_waits_the_same_way(tmp_path, monkeypatch):
    box = Box(tmp_path, monkeypatch, FAKE_AGY_RESPONSE="all well")
    box.windows = low_until_reset(90.0)
    text, why = agy_half.ask("summarise", box.tmp, 60, None, box.pacer())
    assert (text, why) == ("all well", None)
    assert box.at_sleep == [0] * len(box.at_sleep) and sum(box.clock.slept) >= HOUR
    assert len(box.starts_seen()) == 1


def test_the_live_reader_is_the_usage_gates(tmp_path):
    """The pacer's default read is `implement/gemini-usage-gate.py`'s `live_windows`."""
    assert agy_quota.GATE.is_file()
    assert "def live_windows" in agy_quota.GATE.read_text()


def test_a_whole_sweep_paces_its_closing_synthesis_too(tmp_path, monkeypatch):
    """Through `sweep.sweep`: the synthesis `collect` asks of `agy` waits for the
    pacer, so a quota stop on it is run again and the lede is the answer."""
    box = Box(
        tmp_path,
        monkeypatch,
        FAKE_AGY_RESPONSE="All is well here.",
        FAKE_AGY_QUOTA_FIRST="1",
        FAKE_AGY_QUOTA_MATCH="sentence synthesis",
        AUDITS_NO_SYNTH="0",
        AUDITS_NO_OPEN="1",
    )
    monkeypatch.setattr(agy_quota, "QuotaPacer", box.pacer)
    out = Path(box.tmp, "out")
    sweep.sweep(box.tmp, str(out), ["dead-code"], False, True, backend="agy")
    assert (out / "collection" / "synthesis.txt").read_text() == "All is well here."
    assert set(box.at_sleep) == {2}  # held after the stopped synthesis, the 2nd start
    assert len(box.starts_seen()) == 3
