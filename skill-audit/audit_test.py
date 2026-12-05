"""Tests for skill-audit's frontmatter helpers."""

import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from audit import Skill, add_flag, flip_picked, flip_skill, parse_frontmatter

SRC = "---\nname: foo\ndescription: bar\n---\nbody\n"


def test_parse_frontmatter_keeps_later_colons():
    fm = parse_frontmatter(
        "---\nname: grill\ndescription: Use when they say: stop.\n---\nbody\n"
    )
    assert fm == {"name": "grill", "description": "Use when they say: stop."}


def test_add_flag_inserts_after_the_opening_fence_once():
    out, changed = add_flag(SRC)
    assert changed
    assert (
        out.index("disable-model-invocation: true")
        < out.index("name: foo")
        < out.index("description")
    )
    assert out.count("disable-model-invocation") == 1


def test_add_flag_is_idempotent():
    out, _ = add_flag(SRC)
    out2, changed2 = add_flag(out)
    assert not changed2 and out2 == out


def test_add_flag_without_frontmatter_raises():
    with pytest.raises(ValueError):
        add_flag("no fence here\n")


def test_flip_skill_writes_once(tmp_path):
    path = tmp_path / "SKILL.md"
    path.write_text(SRC, encoding="utf-8")
    assert flip_skill(str(path)) is True
    assert "disable-model-invocation: true" in path.read_text(encoding="utf-8")
    assert flip_skill(str(path)) is False


NOW = datetime(2020, 3, 1, tzinfo=UTC)
USED = datetime(2020, 1, 1, tzinfo=UTC)


@pytest.mark.parametrize(
    "model_invocable,last_used,age,stale",
    [
        (True, USED, 60, True),  # older than the 45-day threshold
        (False, USED, 60, False),  # not model-invocable: never stale
        (True, None, None, True),  # never used
        (True, NOW, 0, False),  # used today
    ],
)
def test_skill_make_staleness(model_invocable, last_used, age, stale):
    skill = Skill.make("s", "/x", model_invocable, last_used, NOW, 45)
    assert (skill.age_days, skill.stale) == (age, stale)


def _make_skill(skills_dir, name, *, slash_only=False, frontmatter_name=True):
    d = skills_dir / name
    d.mkdir()
    lines = ["---"]
    if frontmatter_name:
        lines.append(f"name: {name}")
    lines.append("description: d")
    if slash_only:
        lines.append("disable-model-invocation: true")
    lines += ["---", "body", ""]
    (d / "SKILL.md").write_text("\n".join(lines), encoding="utf-8")
    return d / "SKILL.md"


def _log_line(skill, ts):
    return f'{{"skill":"{skill}","timestamp":"{ts}"}}\n'


@pytest.fixture
def env(tmp_path, monkeypatch):
    import audit

    skills = tmp_path / "skills"
    skills.mkdir()
    logs = tmp_path / "logs"
    logs.mkdir()
    monkeypatch.setattr(audit, "SKILLS_DIR", str(skills))
    monkeypatch.setattr(audit, "LOGS_DIR", logs)
    return skills, logs


def test_cli_report_lists_stale_model_invocable_skills(env, capsys):
    import audit

    skills, logs = env
    _make_skill(skills, "never-used")
    _make_skill(skills, "old")
    _make_skill(skills, "fresh")
    _make_skill(skills, "manual", slash_only=True)
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    (logs / "a.jsonl").write_text(
        _log_line("old", "2020-01-01T00:00:00Z")
        + _log_line("old", "2020-01-02T00:00:00Z")
        + _log_line("fresh", now)
        + _log_line("unknown-skill", now)
        + "no skill here\n"
        + '{"skill":"fresh"}\n'  # no timestamp: ignored
        + _log_line("manual", "not-a-date"),  # bad timestamp: ignored
        encoding="utf-8",
    )
    assert audit.main([]) == 0
    out = capsys.readouterr().out
    assert "Skills in" in out and ": 4  |  model-invocable (cost context): 3" in out
    assert "Stale threshold: >45 days" in out
    assert "2 model-invocable skill(s) unused >45d" in out
    assert "last used 2020-01-02" in out  # latest timestamp wins
    assert "last used NEVER" in out
    assert "fresh" in out.split("2 model-invocable")[0]
    assert "fresh" not in out.split("2 model-invocable")[1].split("To flip")[0]
    assert "slash-only" in out
    # model-invocable rows come before slash-only; never-used before older
    table = out.split("-" * 62)[1].split("2 model-invocable")[0]
    order = [ln.split()[0] for ln in table.strip().splitlines()]
    assert order == ["never-used", "old", "fresh", "manual"]
    assert "To flip: uv run --no-project python" in out
    assert "--flip <nums> --skills-dir <workspace>" in out
    assert " 45 --flip" not in out


def test_cli_custom_stale_days_shows_in_flip_hint(env, capsys):
    import audit

    skills, _ = env
    _make_skill(skills, "x")
    audit.main(["10"])
    out = capsys.readouterr().out
    assert "Stale threshold: >10 days" in out and " 10 --flip <nums>" in out


def test_cli_uses_directory_name_without_frontmatter_name(env, capsys):
    import audit

    skills, _ = env
    _make_skill(skills, "dirname", frontmatter_name=False)
    audit.main([])
    assert "dirname" in capsys.readouterr().out


def _workspace(skills, tmp_path):
    """A copy of the skills tree, standing for a code-lane workspace."""
    ws = tmp_path / "workspace"
    shutil.copytree(skills, ws)
    return ws


def _flagged(path):
    return "disable-model-invocation" in path.read_text(encoding="utf-8")


def test_cli_flip_writes_only_in_the_named_workspace(env, tmp_path, capsys):
    import audit

    skills, _ = env
    a = _make_skill(skills, "a")
    b = _make_skill(skills, "b")
    ws = _workspace(skills, tmp_path)
    assert audit.main(["--flip", "1,9", "--skills-dir", str(ws)]) == 0
    out = capsys.readouterr().out
    assert "9: out of range (1–2) — skipped" in out
    assert "1. a: flipped to slash-only" in out or "1. b: flipped to slash-only" in out
    assert [_flagged(a), _flagged(b)] == [False, False], "the live tree is untouched"
    flipped = [n for n in "ab" if _flagged(ws / n / "SKILL.md")]
    assert len(flipped) == 1
    assert "ship" in out and "code lane" in out


def test_cli_flip_twice_says_the_workspace_is_already_flipped(env, tmp_path, capsys):
    import audit

    skills, _ = env
    _make_skill(skills, "only")
    ws = _workspace(skills, tmp_path)
    args = ["--flip", "1", "--skills-dir", str(ws)]
    audit.main(args)
    capsys.readouterr()
    assert audit.main(args) == 0
    assert "1. only: already slash-only" in capsys.readouterr().out


def test_cli_flip_without_a_workspace_is_refused(env, capsys):
    import audit

    skills, _ = env
    a = _make_skill(skills, "a")
    with pytest.raises(SystemExit) as stop:
        audit.main(["--flip", "1"])
    assert stop.value.code == 2
    assert "--flip needs --skills-dir" in capsys.readouterr().err
    assert not _flagged(a)


@pytest.mark.parametrize("through_a_link", [False, True])
def test_cli_flip_refuses_the_live_skills_tree(env, tmp_path, capsys, through_a_link):
    import audit

    skills, _ = env
    a = _make_skill(skills, "a")
    named = skills
    if through_a_link:
        named = tmp_path / "link"
        named.symlink_to(skills)
    with pytest.raises(SystemExit) as stop:
        audit.main(["--flip", "1", "--skills-dir", str(named)])
    assert stop.value.code == 2
    assert "is the live skills tree" in capsys.readouterr().err
    assert not _flagged(a)


def test_cli_flip_refuses_a_workspace_that_does_not_exist(env, tmp_path, capsys):
    import audit

    skills, _ = env
    _make_skill(skills, "a")
    with pytest.raises(SystemExit) as stop:
        audit.main(["--flip", "1", "--skills-dir", str(tmp_path / "gone")])
    assert stop.value.code == 2
    assert "no such folder" in capsys.readouterr().err


def test_cli_flip_fails_on_a_skill_the_workspace_lacks(env, tmp_path, capsys):
    import audit

    skills, _ = env
    _make_skill(skills, "a")
    ws = tmp_path / "empty"
    ws.mkdir()
    assert audit.main(["--flip", "1", "--skills-dir", str(ws)]) == 1
    assert "no a/SKILL.md in" in capsys.readouterr().out
    assert list(ws.iterdir()) == []


def test_cli_flip_never_writes_through_a_link_out_of_the_workspace(
    env, tmp_path, capsys
):
    import audit

    skills, _ = env
    a = _make_skill(skills, "a")
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "a").symlink_to(skills / "a")
    assert audit.main(["--flip", "1", "--skills-dir", str(ws)]) == 1
    assert "points outside" in capsys.readouterr().out
    assert not _flagged(a)


def test_flip_picked_says_already_slash_only_for_a_flagged_skill(env, tmp_path, capsys):
    skills, _ = env
    path = _make_skill(skills, "only")
    ws = _workspace(skills, tmp_path)
    skill = Skill.make("only", str(path), True, None, NOW, 45)
    assert flip_picked([skill], [1], str(ws)) is True
    assert "1. only: flipped to slash-only" in capsys.readouterr().out
    assert flip_picked([skill], [1], str(ws)) is True
    assert "1. only: already slash-only" in capsys.readouterr().out


def test_build_rows_orders_never_used_then_oldest_then_slash_only():
    import audit

    # insertion order is the reverse of the expected order, so a missing sort fails
    model_inv = {"manual": False, "recent": True, "old": True, "never": True}
    paths = {n: f"/{n}" for n in model_inv}
    last = {
        "recent": datetime(2020, 2, 28, tzinfo=UTC),
        "old": datetime(2020, 1, 1, tzinfo=UTC),
    }
    rows = audit.build_rows(paths, model_inv, last, NOW, 45)
    assert [r.name for r in rows] == ["never", "old", "recent", "manual"]


def test_scan_reads_nested_logs_and_skips_dot_named_paths(env):
    """The pass keeps `glob.glob`'s reading rules: subagent logs nest, dot-named
    directories hold no skill and no log."""
    import audit

    skills, logs = env
    _make_skill(skills, "real")
    _make_skill(skills, ".hidden")
    paths, _ = audit.scan_skills(str(skills))
    assert set(paths) == {"real"}
    (logs / "proj" / "sub").mkdir(parents=True)
    (logs / "proj" / "sub" / "a.jsonl").write_text(
        _log_line("real", "2026-01-01T00:00:00Z"), encoding="utf-8"
    )
    (logs / ".dot").mkdir()
    (logs / ".dot" / "b.jsonl").write_text(
        _log_line("real", "2027-01-01T00:00:00Z"), encoding="utf-8"
    )
    last = audit.last_used_by_skill(logs, {"real"})
    assert last["real"].year == 2026
