"""table-statusline.py: Antigravity CLI (agy) payloads, mostly at the
script's command line."""

import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "implement"))
from gemini_usage_fixtures import (
    CACHE_REL,
    cache,
    stamp,
)
from table_statusline_support import (
    cells,
    frame_top,
    plain,
    render,
    render_raw,
    ts,
    usage_line,
)

pytestmark = pytest.mark.usefixtures("isolated_git")


def test_main_agy_context_from_context_window(env, repo):
    session = {
        "product": "antigravity",
        "cwd": str(repo),
        "context_window": {
            "context_window_size": 1_048_576,
            "current_usage": {
                "input_tokens": 63_382,
                "output_tokens": 346,
                "cache_creation_input_tokens": 1_000,
                "cache_read_input_tokens": 20_857,
            },
        },
    }
    out = render_raw(env, json.dumps(session), repo)
    assert "Ctx 85.2k" in cells(plain(out))
    assert out.startswith(frame_top(ts.GREEN))


@pytest.mark.parametrize(
    "tokens,color",
    [
        (145_000, ts.YELLOW),
        (185_000, ts.RED),
    ],
)
def test_main_agy_keeps_140k_and_180k_frame_thresholds(env, repo, tokens, color):
    session = {
        "product": "antigravity",
        "cwd": str(repo),
        "context_window": {
            "context_window_size": 1_048_576,
            "current_usage": {"input_tokens": tokens},
        },
    }
    out = render_raw(env, json.dumps(session), repo)
    assert out.startswith(frame_top(color))


def test_main_agy_null_current_usage_is_new_session(env, repo, tmp_path):
    session = {
        "product": "antigravity",
        "cwd": str(repo),
        "transcript_path": str(tmp_path),  # ignored when agy sends null current_usage
        "context_window": {"context_window_size": 1_048_576, "current_usage": None},
    }
    out = render_raw(env, json.dumps(session), repo)
    assert "Ctx —" in cells(plain(out))
    assert out.startswith(frame_top(ts.PURPLE))


def test_main_absent_current_usage_falls_back_to_transcript(env, repo, tmp_path):
    t = tmp_path / "t.jsonl"
    t.write_text(usage_line(50_000, 0, 0) + "\n")
    session = {
        "product": "antigravity",
        "cwd": str(repo),
        "transcript_path": str(t),
        "context_window": {"context_window_size": 1_048_576},
    }
    out = render_raw(env, json.dumps(session), repo)
    assert "Ctx 50.0k" in cells(plain(out))
    assert out.startswith(frame_top(ts.GREEN))


def test_main_claude_null_current_usage_falls_back_to_transcript(env, repo, tmp_path):
    t = tmp_path / "t.jsonl"
    t.write_text(usage_line(40_000, 0, 0) + "\n")
    session = {
        "cwd": str(repo),
        "transcript_path": str(t),
        "context_window": {"current_usage": None},
    }
    out = render_raw(env, json.dumps(session), repo)
    assert "Ctx 40.0k" in cells(plain(out))
    assert out.startswith(frame_top(ts.GREEN))


@pytest.mark.parametrize(
    "cw",
    [
        "bad",
        {"current_usage": "bad"},
        {"current_usage": {}},
        {"current_usage": {"prompt_tokens": 500}},
        {"current_usage": {"input_tokens": None}},
        {"current_usage": {"input_tokens": "bad"}},
        {"current_usage": {"input_tokens": True}},
        {"current_usage": {"input_tokens": -5}},
    ],
)
def test_main_agy_malformed_context_window_is_unknown_orange(env, repo, cw):
    session = {"product": "antigravity", "cwd": str(repo), "context_window": cw}
    out = render_raw(env, json.dumps(session), repo)
    assert "Ctx ?" in cells(plain(out))
    assert out.startswith(frame_top(ts.ORANGE))


@pytest.mark.parametrize("bad_val", [float("nan"), float("inf"), float("-inf")])
def test_context_window_tokens_rejects_non_finite_counts(bad_val):
    data = {"context_window": {"current_usage": {"input_tokens": bad_val}}}
    assert ts.context_window_tokens(data) == (True, None)


@pytest.mark.parametrize(
    "display_name,effort,expected",
    [
        ("Gemini 4 Neon (High)", "high", "Neon (H)"),
        ("Gemini 4 Carbon (Medium)", "medium", "Carbon (M)"),
        ("Gemini 4 Argon (Medium)", "medium", "Argon (M)"),
        ("Gemini 3.1 Pro (Low)", "low", "Pro (L)"),
        ("Gemini 2.5 Flash Lite (Low)", "low", "Flash Lite (L)"),
        ("Gemini 2.5 Flash", None, "Flash"),
        ("Gemini 4", "high", "G 4 (H)"),
    ],
)
def test_main_agy_model_shows_variant_and_effort(
    env, repo, display_name, effort, expected
):
    model = {"display_name": display_name}
    if effort is not None:
        model["effort"] = effort
    session = {"product": "antigravity", "cwd": str(repo), "model": model}
    out = render(env, session, repo)
    assert cells(out)[0] == expected


def test_main_claude_model_parenthetical_stays_compact(env, repo):
    session = {
        "cwd": str(repo),
        "model": {"display_name": "Opus 4.8 (1M context)"},
        "effort": {"level": "medium"},
    }
    out = render(env, session, repo)
    assert cells(out)[0] == "O 4.8 (M)"


def test_main_agy_full_row_drops_gem_prefix_and_uses_pink_quota_color(env, repo):
    now = time.time()
    session = {
        "product": "antigravity",
        "model": {"display_name": "Gemini 4 Neon (High)", "effort": "high"},
        "workspace": {"current_dir": str(repo)},
        "context_window": {
            "context_window_size": 1_048_576,
            "current_usage": {
                "input_tokens": 63_382,
                "cache_read_input_tokens": 20_857,
                "cache_creation_input_tokens": 1_000,
            },
        },
        "quota": {
            "gemini-weekly": {
                "remaining_fraction": 0.88,
                "reset_time": stamp(now + 5 * 86400 + 600),
            },
            "gemini-5h": {
                "remaining_fraction": 0.96,
                "reset_time": stamp(now + 2 * 3600),
            },
        },
    }
    raw_out = render_raw(env, json.dumps(session), repo)
    assert cells(plain(raw_out)) == [
        "Neon (H)",
        "proj",
        "Ctx 85.2k",
        "5h 4% · 7d 12% 5d",
        "⎇ main +0,-0",
    ]
    data_line = raw_out.splitlines()[1]
    assert ts.paint("Neon (H)", ts.PURPLE) in data_line
    assert ts.paint("proj", ts.CYAN) in data_line
    assert ts.paint("Ctx 85.2k", ts.ORANGE) in data_line
    assert ts.paint("5h 4% · 7d 12% 5d", ts.PINK) in data_line
    assert ts.paint("⎇ main +0,-0", ts.GREEN) in data_line


def test_main_agy_omits_claude_usage_even_if_rate_limits_present(env, repo):
    now = time.time()
    session = {
        "product": "antigravity",
        "cwd": str(repo),
        "rate_limits": {
            "five_hour": {"used_percentage": 55, "resets_at": now + 3600},
            "seven_day": {"used_percentage": 80, "resets_at": now + 2 * 86400},
        },
    }
    out = render(env, session, repo)
    assert "55%" not in out and "80%" not in out
    assert "?" in cells(out)
    assert "Gem ?" not in cells(out)
    assert not (Path(env["HOME"]) / ".cache/agent-skills/claude-usage.json").exists()


def test_main_claude_keeps_gem_prefix_and_yellow_color(env, repo):
    path = Path(env["HOME"]) / CACHE_REL
    path.parent.mkdir(parents=True)
    now = time.time()
    path.write_text(json.dumps(cache(12, resets=now + 3 * 86400 + 600, five_hour=4)))
    raw_out = render_raw(env, json.dumps({"cwd": str(repo)}), repo)
    assert ts.paint("Gem 5h 4% · 7d 12% 3d", ts.YELLOW) in raw_out.splitlines()[1]
