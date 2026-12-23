"""The status line writes Claude's usage cache: each render of
`table-statusline.py` stores the session JSON's `rate_limits` block where
`multi-axis-code-review/claude-usage-gate.py` reads it.

Seam: the status line's command line (session JSON on stdin) against a
temporary `$HOME`; the cache file is the observable.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
LINE = HERE / "table-statusline.py"
sys.path.insert(0, str(HERE.parents[1] / "implement"))
from gemini_usage_fixtures import install_agy

NO_BLOCK = {"model": {"display_name": "Opus 4.8"}}


def render(home, session):
    stub = home / "bin"
    stub.mkdir(exist_ok=True)
    install_agy(stub)
    env = {"HOME": str(home), "PATH": f"{stub}:{os.environ['PATH']}"}
    p = subprocess.run(
        [sys.executable, LINE],
        input=json.dumps(session),
        env=env,
        capture_output=True,
        text=True,
        cwd=home,
    )
    assert p.returncode == 0, p.stderr
    assert not (home / "agy-called").exists(), "a render called agy"
    path = home / ".cache/agent-skills/claude-usage.json"
    return json.loads(path.read_text()) if path.exists() else None


def block(resets, five_hour, seven=42):
    return {
        "five_hour": {"used_percentage": five_hour, "resets_at": resets},
        "seven_day": {"used_percentage": seven, "resets_at": resets + 86400},
    }


@pytest.fixture
def resets():
    return int(time.time()) + 7200


@pytest.fixture
def limits(resets):
    return block(resets, 12.5)


@pytest.fixture
def seeded(tmp_path, limits):
    render(tmp_path, {"rate_limits": limits})
    return tmp_path


def test_absent_block_writes_no_cache(tmp_path):
    assert render(tmp_path, NO_BLOCK) is None, "absent block wrote a cache"


def test_block_is_stored_with_a_fetch_time(tmp_path, limits):
    got = render(tmp_path, {"rate_limits": limits})
    assert got["rate_limits"] == limits, got
    assert abs(got["fetched"] - time.time()) < 60, got


def test_render_without_the_block_keeps_the_cache(seeded, limits):
    again = render(seeded, NO_BLOCK)
    assert again["rate_limits"] == limits, (
        "a render without the block clobbered the cache"
    )


def test_malformed_block_keeps_the_cache(seeded, limits):
    bad = render(
        seeded, {"rate_limits": {"five_hour": {"used_percentage": "x", "resets_at": 1}}}
    )
    assert bad["rate_limits"] == limits, "a malformed block clobbered the cache"


def test_block_with_one_malformed_window_is_not_stored_in_part(seeded, limits, resets):
    half = {
        "five_hour": {"used_percentage": 100.5, "resets_at": resets},
        "seven_day": {"used_percentage": 50, "resets_at": resets + 86400},
    }
    assert render(seeded, {"rate_limits": half})["rate_limits"] == limits, (
        "a block with one malformed window was stored in part"
    )


def test_idle_sessions_lower_reading_of_the_same_window_is_ignored(
    seeded, limits, resets
):
    idle = {
        "five_hour": {"used_percentage": 3, "resets_at": resets},
        "seven_day": {"used_percentage": 1, "resets_at": resets + 86400},
    }
    assert render(seeded, {"rate_limits": idle})["rate_limits"] == limits, (
        "an idle session's lower reading of the same window replaced a higher one"
    )


def test_a_new_window_replaces_the_old_and_an_older_one_does_not(
    seeded, limits, resets
):
    rolled = {
        "five_hour": {"used_percentage": 2, "resets_at": resets + 18000},
        "seven_day": limits["seven_day"],
    }
    got = render(seeded, {"rate_limits": rolled})["rate_limits"]
    assert got["five_hour"]["used_percentage"] == 2, (
        "a new window did not replace the old"
    )
    older = {"five_hour": limits["five_hour"]}
    assert (
        render(seeded, {"rate_limits": older})["rate_limits"]["five_hour"][
            "used_percentage"
        ]
        == 2
    ), "a window older than the cached one replaced it"


def test_each_render_feeds_the_session_to_the_usage_snapshot_publisher(
    tmp_path, limits
):
    """#2429: research-queue's publisher, when checked out, gets the session JSON."""
    scripts = tmp_path / "src/research-queue/scripts"
    scripts.mkdir(parents=True)
    (scripts / "publish-usage.sh").write_text('cat > "$HOME/published.json"\n')
    session = {"rate_limits": limits}
    render(tmp_path, session)
    assert json.loads((tmp_path / "published.json").read_text()) == session


def test_an_agy_render_publishes_nothing(tmp_path):
    scripts = tmp_path / "src/research-queue/scripts"
    scripts.mkdir(parents=True)
    (scripts / "publish-usage.sh").write_text('cat > "$HOME/published.json"\n')
    render(tmp_path, {"product": "antigravity"})
    assert not (tmp_path / "published.json").exists()


def session(sid, limits):
    return {"session_id": sid, "rate_limits": limits}


def five_hour_pct(got):
    return got["rate_limits"]["five_hour"]["used_percentage"]


def test_a_session_whose_reading_drops_on_the_same_reset_time_lowers_the_cache(
    tmp_path, resets
):
    render(tmp_path, session("a", block(resets, 92)))
    got = render(tmp_path, session("a", block(resets, 0)))
    assert five_hour_pct(got) == 0, "a mid-week usage reset never reached the cache"


def test_an_idle_session_repeating_its_old_reading_leaves_the_reset_in_place(
    tmp_path, resets
):
    render(tmp_path, session("idle", block(resets, 92)))
    render(tmp_path, session("live", block(resets, 92)))
    render(tmp_path, session("live", block(resets, 0)))
    got = render(tmp_path, session("idle", block(resets, 92)))
    assert five_hour_pct(got) == 0, "an idle session's repeat undid the reset"


def test_an_idle_session_repeating_a_lower_number_does_not_lower_a_higher_one(
    tmp_path, resets
):
    render(tmp_path, session("idle", block(resets, 50)))
    render(tmp_path, session("live", block(resets, 50)))
    render(tmp_path, session("live", block(resets, 92)))
    got = render(tmp_path, session("idle", block(resets, 50)))
    assert five_hour_pct(got) == 92, "an idle session lowered a newer, higher reading"


def test_a_first_seen_session_does_not_replace_an_existing_reading(tmp_path, resets):
    render(tmp_path, session("a", block(resets, 92)))
    got = render(tmp_path, session("b", block(resets, 10)))
    assert five_hour_pct(got) == 92, "a first-seen session replaced the cached reading"
    got = render(tmp_path, session("b", block(resets, 11)))
    assert five_hour_pct(got) == 11, (
        "the session's baseline was not kept for its next change"
    )


def test_remembered_sessions_are_bounded(tmp_path, resets):
    for i in range(300):
        got = render(tmp_path, session(f"s{i}", block(resets, 5)))
    assert len(got.get("sessions", {})) <= 50, "session memory grows without limit"


def test_a_session_that_rendered_recently_keeps_its_baseline_under_the_bound(
    tmp_path, resets
):
    render(tmp_path, session("live", block(resets, 92)))
    for i in range(40):
        render(tmp_path, session(f"a{i}", block(resets, 92)))
    render(tmp_path, session("live", block(resets, 92)))
    for i in range(40):
        render(tmp_path, session(f"b{i}", block(resets, 92)))
    got = render(tmp_path, session("live", block(resets, 0)))
    assert five_hour_pct(got) == 0, "a recently rendering session lost its baseline"


def test_a_render_without_a_session_id_keeps_every_remembered_baseline(
    tmp_path, resets
):
    render(tmp_path, session("a", block(resets, 92)))
    render(tmp_path, {"rate_limits": block(resets, 92)})
    got = render(tmp_path, session("a", block(resets, 0)))
    assert five_hour_pct(got) == 0, "an id-less render wiped the baselines"


def test_a_render_with_one_window_keeps_the_sessions_other_baseline(tmp_path, resets):
    render(tmp_path, session("a", block(resets, 5, seven=92)))
    render(tmp_path, session("a", {"five_hour": block(resets, 5)["five_hour"]}))
    got = render(tmp_path, session("a", block(resets, 5, seven=0)))
    assert got["rate_limits"]["seven_day"]["used_percentage"] == 0, (
        "a one-window render dropped the other window's baseline"
    )
