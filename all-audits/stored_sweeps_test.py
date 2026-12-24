"""`stored_sweeps`' tracker calls, run against `MemoryTracker` instead of a fake `gh` (#1879)."""

import contextlib
import json
import os
from pathlib import Path

import owners
import stored_sweeps
import tracker_memory


def mem(monkeypatch, **kw):
    t = tracker_memory.MemoryTracker(**kw)
    monkeypatch.setattr(stored_sweeps, "new_tracker", lambda slug=None: t)
    return t


def test_repo_identity_refuses_when_the_owner_list_is_unreadable(monkeypatch, tmp_path):
    mem(monkeypatch, identity=("caneff", "r"))
    monkeypatch.setattr(owners, "OWNERS_FILE", str(tmp_path / "missing"))
    slug, why = stored_sweeps.repo_identity(str(tmp_path))
    assert slug is None and "owner list unreadable" in why


def test_repo_identity_accepts_the_owner_and_refuses_another(monkeypatch, tmp_path):
    mem(monkeypatch, identity=("caneff", "r"))
    assert stored_sweeps.repo_identity(str(tmp_path)) == ("caneff/r", None)
    mem(monkeypatch, identity=("someone", "r"))
    assert stored_sweeps.repo_identity(str(tmp_path)) == (
        None,
        "owner is someone, not on the owned-owners list",
    )
    mem(monkeypatch, identity=("chinstrap45", "r"))
    assert stored_sweeps.repo_identity(str(tmp_path)) == ("chinstrap45/r", None)
    mem(monkeypatch, broken={"repo_identity": "gh down"})
    slug, why = stored_sweeps.repo_identity(str(tmp_path))
    assert slug is None and "gh down" in why


def test_label_refusal_reads_the_repos_label_names(monkeypatch):
    mem(monkeypatch, labels_defined=["needs-triage"])
    assert stored_sweeps.label_refusal("caneff/r", "needs-triage") is None
    assert "missing" in stored_sweeps.label_refusal("caneff/r", "other")
    mem(monkeypatch, broken={"label_names": "gh down"})
    assert "gh down" in stored_sweeps.label_refusal("caneff/r", "needs-triage")


def test_open_specs_of_names_the_open_issues_that_carry_the_sweep_line(
    monkeypatch, tmp_path
):
    sweep = str(tmp_path / "repo" / "sweep-1")
    body = f"Sweep run: /x/{Path(sweep).parent.name}/sweep-1\n"
    mem(
        monkeypatch,
        issues=[
            {"number": 4, "state": "open", "body": body, "labels": []},
            {"number": 5, "state": "open", "body": "unrelated", "labels": []},
            {"number": 6, "state": "closed", "body": body, "labels": []},
        ],
    )
    assert stored_sweeps.open_specs_of(sweep, {"repo": "caneff/repo"}) == ([4], None)


def test_file_audit_record_files_the_issue_and_posts_the_rest_as_comments(
    monkeypatch, tmp_path
):
    t = mem(
        monkeypatch, issues=[{"number": 1, "state": "open", "body": "", "labels": []}]
    )
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    stored = tmp_path / "repo" / "stored"
    stored.mkdir(parents=True)
    url, error = stored_sweeps.file_audit_record(
        str(stored),
        "Audit record: r s",
        "needs-triage",
        ["first", "second"],
        {"repo": "caneff/r"},
    )
    assert error is None and url.endswith("/issues/2")
    assert t.issue(2)["body"].startswith("first\n") and t.comments == [(2, "second")]
    assert [c["body"] for c in t.issue_view(2, "comments")["comments"]] == ["second"]
    history = tmp_path / "data" / "all-audits" / ".records" / "repo.jsonl"
    lines = history.read_text(encoding="utf-8").splitlines()
    assert [json.loads(line) for line in lines] == [{"sweep": "stored", "url": url}]


def test_stored_sweeps_base_needs_no_home_when_xdg_data_home_is_set(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setattr(
        Path, "expanduser", lambda self: (_ for _ in ()).throw(RuntimeError("no home"))
    )
    assert stored_sweeps.stored_sweeps_base() == str(tmp_path / "all-audits")


def test_repo_sweep_dirs_never_reads_a_dot_directory_as_a_repo_or_sweep(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    base = tmp_path / "all-audits"
    (base / "repo" / "s1").mkdir(parents=True)
    (base / ".records" / "s1").mkdir(parents=True)
    (base / "repo" / ".hidden").mkdir()
    assert stored_sweeps.repo_sweep_dirs() == [str(base / "repo" / "s1")]
    assert stored_sweeps.repo_sweep_dirs(sweep_id=".hidden") == [
        str(base / "repo" / ".hidden")
    ]


def test_prune_closed_sweeps_never_deletes_through_a_dot_directory(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    base = tmp_path / "all-audits"
    old = 1_000_000
    for d in (
        base / ".records" / "s1",
        base / "repo" / ".hidden",
        base / "multi" / ".idx",
    ):
        d.mkdir(parents=True)
        os.utime(d, (old, old))
    stored_sweeps.prune_closed_sweeps(1)
    assert (base / ".records" / "s1").is_dir()
    assert (base / "repo" / ".hidden").is_dir()
    assert (base / "multi" / ".idx").is_dir()


def test_repo_identity_refuses_an_empty_repo_name(monkeypatch, tmp_path):
    mem(monkeypatch, identity=("caneff", "r"))
    monkeypatch.chdir(tmp_path)
    assert stored_sweeps.repo_identity("") == (None, "no such directory")


def test_write_json_leaves_the_old_file_whole_when_the_write_is_interrupted(
    monkeypatch, tmp_path
):
    path = tmp_path / "r.json"
    stored_sweeps.write_json(path, {"old": True})

    def boom(*a, **k):
        raise KeyboardInterrupt

    monkeypatch.setattr(stored_sweeps.records.json, "dump", boom)
    with contextlib.suppress(KeyboardInterrupt):
        stored_sweeps.write_json(path, {"new": True})
    assert json.loads(path.read_text()) == {"old": True}
