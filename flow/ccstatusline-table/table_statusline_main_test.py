"""table-statusline.py: `main`.

Seam: the script's command line (session JSON on stdin, a temp transcript,
a temp git repo, a temp `$HOME`), and `ts.main` in-process; the rendered table
is the observable.
"""

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "implement"))
from gemini_usage_fixtures import (
    CACHE_REL,
    cache,
    token_path,
)
from table_statusline_support import (
    LINE,
    cells,
    frame_top,
    plain,
    raise_type_error,
    render,
    render_raw,
    run_main,
    ts,
    usage_line,
)

pytestmark = pytest.mark.usefixtures("isolated_git")


def test_main_renders_cells(env, repo, tmp_path):
    t = tmp_path / "t.jsonl"
    t.write_text(usage_line(1000, 40000, 1500) + "\n")  # 42.5k
    (repo / "f.txt").write_text("a\nb\nc\n")
    now = time.time()
    session = {
        "model": {"display_name": "Opus 4.8"},
        "workspace": {"current_dir": str(repo)},
        "transcript_path": str(t),
        "effort": {"level": "medium"},
        "rate_limits": {
            "five_hour": {"used_percentage": 12.9, "resets_at": now + 3 * 3600 + 630},
            "seven_day": {
                "used_percentage": 42.1,
                "resets_at": now + 2 * 86400 + 3 * 3600 + 1830,
            },
        },
    }
    assert render_raw(env, json.dumps(session), repo).startswith(
        frame_top(ts.GREEN)
    )  # a read transcript paints green
    out = render(env, session, repo)
    assert cells(out) == [
        "O 4.8 (M)",
        "proj",
        "Ctx 42.5k",
        "42% 2d · 12% 3h",
        "Gem ?",
        "⎇ main +1,-0",
    ]
    assert out.splitlines()[0].startswith("╭") and out.splitlines()[-1].startswith("╰")


def test_main_usage_cell_absent_without_rate_limits(env, repo):
    out = render(env, {"model": {"display_name": "Opus 4.8"}, "cwd": str(repo)}, repo)
    assert cells(out)[:3] == ["O 4.8", "proj", "Ctx —"]
    assert not any("%" in c for c in cells(out))


def test_main_usage_cell_single_window(env, repo):
    session = {
        "cwd": str(repo),
        "rate_limits": {
            "five_hour": {"used_percentage": 7, "resets_at": time.time() + 90 * 60}
        },
    }
    out = render(env, session, repo)
    assert "7% 1h" in out


def test_main_frame_color_follows_context(env, repo, tmp_path):
    t = tmp_path / "t.jsonl"
    t.write_text(usage_line(190_000, 0, 0) + "\n")
    out = render_raw(
        env, json.dumps({"cwd": str(repo), "transcript_path": str(t)}), repo
    )
    assert out.startswith(frame_top(ts.RED))


def test_main_garbage_stdin_still_renders(env, tmp_path):
    assert "Ctx —" in plain(render_raw(env, "not json", tmp_path))


def test_main_does_not_swallow_a_stdin_programming_error(monkeypatch, capsys, env):
    monkeypatch.setattr(ts.json, "loads", raise_type_error)
    with pytest.raises(TypeError):
        run_main(monkeypatch, capsys, env, {})


def test_main_gemini_cell_from_a_cached_reading(env, repo):
    path = Path(env["HOME"]) / CACHE_REL
    path.parent.mkdir(parents=True)
    now = time.time()
    path.write_text(json.dumps(cache(12, resets=now + 3 * 86400 + 600, five_hour=4)))
    out = render(env, {"cwd": str(repo)}, repo)
    assert "Gem 5h 4% · 7d 12% 3d" in cells(out)


def test_main_gemini_cell_with_no_cache_is_an_unknown_marker(env, repo):
    out = render(env, {"cwd": str(repo)}, repo)
    assert "Gem ?" in cells(out)
    assert not any("100%" in c for c in cells(out))


def test_main_gemini_cell_with_no_login_says_login(env, repo):
    token_path(env["HOME"]).unlink()
    out = render(env, {"cwd": str(repo)}, repo)
    assert "Gem login" in cells(out)
    assert not (Path(env["HOME"]) / "agy-called").exists()


def test_main_gemini_cell_is_unknown_when_its_helper_prints_nothing(
    monkeypatch, capsys, env, repo
):
    """A helper that crashed or timed out prints nothing: the cell says unknown, never vanishes."""
    real = ts.run

    def silent_gemini(cmd, *args, **kwargs):
        return "" if cmd[-1].endswith("gemini-usage.py") else real(cmd, *args, **kwargs)

    monkeypatch.setattr(ts, "run", silent_gemini)
    out = run_main(monkeypatch, capsys, env, {"cwd": str(repo)})
    assert "Gem ?" in cells(out)


def test_main_graft_line_when_wired(env, repo):
    helper = repo / ".claude" / "helpers"
    helper.mkdir(parents=True)
    (helper / "graft-statusline.cjs").write_text("console.log('graft 12 nodes')\n")
    out = render(
        env, {"workspace": {"current_dir": str(repo), "project_dir": str(repo)}}, repo
    )
    assert out.splitlines()[-1] == "graft 12 nodes"


# --- main, in-process (so coverage sees `main` and its nested cells) --------


def test_main_in_process_full_row(monkeypatch, capsys, env, repo, tmp_path):
    t = tmp_path / "t.jsonl"
    t.write_text(usage_line(500, 20000, 0) + "\n")
    now = time.time()
    session = {
        "model": {"display_name": "Sonnet 5.5"},
        "workspace": {"current_dir": str(repo)},
        "transcript_path": str(t),
        "rate_limits": {
            "seven_day": {"used_percentage": 50, "resets_at": now + 86400 + 1830}
        },
    }
    out = run_main(monkeypatch, capsys, env, session)
    assert cells(out) == [
        "S 5.5",
        "proj",
        "Ctx 20.5k",
        "50% 1d",
        "Gem ?",
        "⎇ main +0,-0",
    ]


def test_main_in_process_empty_stdin(monkeypatch, capsys, env, tmp_path):
    monkeypatch.chdir(tmp_path)
    out = run_main(monkeypatch, capsys, env, None, raw="")
    assert "Ctx —" in out


def test_main_unreadable_transcript_has_its_own_marker(env, repo, tmp_path):
    session = {"cwd": str(repo), "transcript_path": str(tmp_path)}  # a directory
    out = render_raw(env, json.dumps(session), repo)
    assert "Ctx ?" in plain(out)
    assert "Ctx —" not in plain(out)
    assert out.startswith(frame_top(ts.ORANGE))  # not the purple "no data yet" frame


def test_main_new_session_keeps_no_data_marker(env, repo):
    out = render_raw(env, json.dumps({"cwd": str(repo)}), repo)
    assert "Ctx —" in plain(out)
    assert out.startswith(frame_top(ts.PURPLE))


def test_usage_cell_does_not_swallow_programming_errors(monkeypatch, capsys, env, repo):
    real = ts.subprocess.run

    def run(cmd, *a, **k):
        if str(cmd[0]).endswith("usage-segment.sh"):
            raise TypeError("bug")
        return real(cmd, *a, **k)

    monkeypatch.setattr(ts.subprocess, "run", run)
    with pytest.raises(TypeError):
        run_main(monkeypatch, capsys, env, {"cwd": str(repo)})


def test_failed_helper_load_is_logged(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(ts, "CFG", tmp_path)  # no claude-usage.py here
    ts.write_usage_cache({})
    assert "claude-usage" in capsys.readouterr().err


def test_helper_load_ok_is_silent(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    ts.write_usage_cache({})
    assert capsys.readouterr().err == ""


def test_render_fails_when_a_render_called_agy(env, repo):
    (Path(env["HOME"]) / "agy-called").touch()
    with pytest.raises(AssertionError, match="a render called agy"):
        render(env, {"cwd": str(repo)}, repo)


def test_a_helper_the_script_cannot_load_is_named_on_stderr(env, tmp_path):
    lone = tmp_path / "lone"
    lone.mkdir()
    shutil.copy(LINE, lone)  # no helpers/ beside it
    p = subprocess.run(
        [sys.executable, str(lone / "table-statusline.py")],
        input="{}",
        env=env,
        capture_output=True,
        text=True,
        cwd=tmp_path,
    )
    assert p.returncode == 0, p.stderr
    assert "claude-usage cache not written" in p.stderr


def test_an_unwritable_usage_cache_is_named_on_stderr(monkeypatch, tmp_path, capsys):
    """An OSError from the cache write reaches the caller, which names it."""
    (tmp_path / ".cache").write_text("a file where the cache directory goes")
    monkeypatch.setenv("HOME", str(tmp_path))
    block = {"used_percentage": 1, "resets_at": int(time.time()) + 7200}
    ts.write_usage_cache({"rate_limits": {"five_hour": block}})
    assert "claude-usage cache not written" in capsys.readouterr().err
