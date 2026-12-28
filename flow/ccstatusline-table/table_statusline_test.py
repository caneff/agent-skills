import json
import os
import re
from pathlib import Path

import pytest
from table_statusline_support import (
    git,
    plain,
    raise_type_error,
    scrub_git_env,
    ts,
    usage_line,
)

pytestmark = pytest.mark.usefixtures("isolated_git")


def test_dwidth_counts_emoji_as_two():
    assert ts.dwidth("🏰 idle") == 7
    assert ts.dwidth("abc") == 3
    assert ts.dwidth("main") == 4


def test_dwidth_zero_width_marks():
    assert ts.dwidth("a‍b") == 2  # ZWJ
    assert ts.dwidth("é") == 1  # combining acute


def test_table_rows_have_equal_visible_width():
    out = ts.table(
        [[("a", ts.FG), ("bb", ts.FG)], [("ccc", ts.FG), ("d", ts.FG)]], ts.GREEN
    )
    lines = out.splitlines()
    assert {ts.dwidth(plain(line)) for line in lines} == {ts.dwidth(plain(lines[0]))}
    assert "╭" in lines[0] and "┬" in lines[0]
    assert "├" in lines[2] and "╰" in lines[-1]


def test_table_pads_short_rows():
    out = ts.table([[("a", ts.FG), ("b", ts.FG)], [("c", ts.FG)]], ts.GREEN)
    assert len({ts.dwidth(plain(line)) for line in out.splitlines()}) == 1


@pytest.mark.parametrize(
    "tokens,color",
    [
        (0, ts.PURPLE),
        (139_000, ts.GREEN),
        (140_000, ts.YELLOW),
        (179_000, ts.YELLOW),
        (180_000, ts.RED),
        (250_000, ts.RED),
    ],
)
def test_frame_color(tokens, color):
    assert ts.frame_color(tokens) == color


def test_window_text():
    now = 1_000_000.0
    full = {"used_percentage": 42.9, "resets_at": now + 2 * 86400 + 3 * 3600 + 1830}
    assert ts.window_text(full, now) == "42% 2d"
    assert (
        ts.window_text({"used_percentage": 12, "resets_at": now + 3 * 3600 + 630}, now)
        == "12% 3h"
    )
    assert ts.window_text({"used_percentage": 1, "resets_at": now + 90}, now) == "1% 1m"
    assert ts.window_text({"used_percentage": 1, "resets_at": now + 30}, now) == "1% 0m"
    assert ts.window_text({"used_percentage": 1, "resets_at": now - 5}, now) == "1% 0m"
    assert ts.window_text({"used_percentage": 7}, now) == "7%"
    assert ts.window_text({"resets_at": now + 90}, now) == "1m"
    assert ts.window_text({}, now) == ""
    assert ts.window_text(None, now) == ""


def test_context_tokens_takes_latest_usage(tmp_path):
    t = tmp_path / "t.jsonl"
    t.write_text(
        "\n".join(
            [
                usage_line(1, 2, 3),
                "not json",
                json.dumps({"message": {}}),
                usage_line(100, 2000, 30000),
            ]
        )
    )
    assert ts.context_tokens(str(t)) == 32100


def test_context_tokens_missing_or_empty_path(tmp_path):
    assert ts.context_tokens("") == 0
    assert ts.context_tokens(str(tmp_path / "absent.jsonl")) == 0


def test_context_tokens_no_usage_lines(tmp_path):
    t = tmp_path / "t.jsonl"
    t.write_text('{"type":"user"}\n')
    assert ts.context_tokens(str(t)) == 0


def test_context_tokens_unreadable_transcript_is_none(tmp_path):
    assert ts.context_tokens(str(tmp_path)) is None


def test_context_tokens_skips_torn_and_odd_lines(tmp_path):
    t = tmp_path / "t.jsonl"
    t.write_text(
        "\n".join(['{"message": {"usa', "[1]", '{"message": "x"}', usage_line(5, 0, 0)])
    )
    assert ts.context_tokens(str(t)) == 5


def test_context_tokens_skips_a_non_numeric_count(tmp_path):
    t = tmp_path / "t.jsonl"
    t.write_text("\n".join([usage_line(7, 0, 0), usage_line(None, 5, 0)]))
    assert ts.context_tokens(str(t)) == 7


def test_context_tokens_unsearchable_parent_is_none(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("root searches any directory")
    locked = tmp_path / "locked"
    locked.mkdir()
    (locked / "t.jsonl").write_text(usage_line(5, 0, 0))
    locked.chmod(0)
    try:
        assert ts.context_tokens(str(locked / "t.jsonl")) is None
    finally:
        locked.chmod(0o755)


def test_frame_color_unreadable_is_not_the_new_session_color():
    assert ts.frame_color(None) not in (ts.PURPLE, ts.GREEN, ts.YELLOW, ts.RED)


def test_git_not_a_repo(tmp_path):
    assert ts.git(str(tmp_path)) == ("", "", "")


def test_git_clean_repo(repo):
    branch, changes, root = ts.git(str(repo))
    assert branch == "⎇ main"
    assert changes == "+0,-0"
    assert Path(root).resolve() == repo.resolve()


def test_git_counts_insertions_and_deletions(repo):
    (repo / "f.txt").write_text("a\nx\ny\nz\n")
    _, changes, _ = ts.git(str(repo))
    assert changes == "+3,-1"


def test_git_detached_head_shows_short_sha(repo):
    git(repo, "checkout", "-q", "--detach")
    branch, _, _ = ts.git(str(repo))
    assert re.fullmatch(r"⎇ [0-9a-f]{4,}", branch)


def test_git_linked_worktree_reports_main_root(repo, tmp_path):
    wt = tmp_path / "linked"
    git(repo, "worktree", "add", "-q", "-b", "side", str(wt))
    branch, _, root = ts.git(str(wt))
    assert branch == "⎇ side"
    assert Path(root).resolve() == repo.resolve()


def test_git_missing_binary_is_blank(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    assert ts.git(str(tmp_path)) == ("", "", "")


def test_git_non_utf8_output_is_decoded_leniently(repo):
    git(repo, "config", "core.quotePath", "false")
    (
        repo / "caf\xe9.txt".encode("latin-1").decode("utf-8", "surrogateescape")
    ).write_text("x\n")
    git(repo, "add", ".")
    _, changes, _ = ts.git(str(repo))
    assert changes == "+1,-0"


def test_git_does_not_swallow_programming_errors(monkeypatch, tmp_path):
    monkeypatch.setattr(ts.subprocess, "run", raise_type_error)
    with pytest.raises(TypeError):
        ts.git(str(tmp_path))


def test_run_does_not_swallow_programming_errors(monkeypatch):
    monkeypatch.setattr(ts.subprocess, "run", raise_type_error)
    with pytest.raises(TypeError):
        ts.run(["x"], b"")


def test_scrub_git_env_drops_exported_git_vars(monkeypatch, tmp_path):
    monkeypatch.setenv("GIT_DIR", "/nowhere")
    scrub_git_env(monkeypatch, tmp_path)
    assert "GIT_DIR" not in os.environ
