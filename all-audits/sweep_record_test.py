import contextlib
import json
import re
import time
from pathlib import Path

import fixture_identity
import pytest
import shellcmd
import sweep_record
from driver_testlib import (
    _bodies,
    _finding,
    _gh_calls,
    _git_out,
    _multi,
    _multi_fixture,
    _record_env,
    _stored_sweeps,
)


def test_report_headings_reads_the_first_html_of_the_audit_folder(tmp_path):
    collection = str(tmp_path)
    assert sweep_record._report_headings(collection, "dead-code") == []
    Path(collection, "dead-code").mkdir(parents=True)
    Path(collection, "dead-code", "notes.txt").write_text("<h1>not html</h1>")
    assert sweep_record._report_headings(collection, "dead-code") == []
    Path(collection, "dead-code", "b.html").write_text("<h1>Second</h1>")
    Path(collection, "dead-code", "a.html").write_text(
        "<h1> Dead  code </h1><p>body</p><h2></h2><h3>Kept <em>here</em></h3><h4>Too deep</h4>"
    )
    assert sweep_record._report_headings(collection, "dead-code") == [
        "Dead code",
        "Kept here",
    ]


def _stored_record(tmp, name):
    sweep = next(Path(tmp, "data", "all-audits", name).iterdir()).name
    return json.loads(
        Path(tmp, "data", "all-audits", name, sweep, "audit-record.json").read_text()
    )


def test_record_one_issue_with_the_mapped_label_holding_every_finding_of_every_audit(
    tmp_path,
):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    Path(a, "docs", "agents").mkdir(parents=True)
    Path(a, "docs", "agents", "triage-labels.md").write_text(
        "| Label in mattpocock/skills | Label in our tracker | Meaning |\n| --- | --- | --- |\n"
        "| `needs-triage` | `to-look-at` | x |\n| `needs-info` | `info` | y |\n"
    )
    _git_out(a, "add", ".")
    _git_out(a, *fixture_identity.c_args(), "commit", "-q", "-m", "labels")
    _git_out(a, "push", "-q", "origin", "main")
    rows = [_finding(1), _finding(2), _finding(3)]
    r = _multi(
        [a],
        env,
        "--only",
        "dead-code,domain-drift",
        **_record_env(tmp, rows, FAKE_GH_LABELS='[{"name":"to-look-at"}]'),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    creates = _gh_calls(env, "issue create")
    assert len(creates) == 1, creates
    assert "--label to-look-at" in creates[0], creates[0]
    body = _bodies(env)
    for audit in ("dead-code", "domain-drift"):
        section = body.split(f"### {audit}\n", 1)[1].split("\n### ", 1)[0]
        for n in (1, 2, 3):
            assert f"unused helper number {n}" in section, (audit, n)
            assert (
                f"src/mod{n}.py:{10 + n}" in section and f"delete helper{n}" in section
            )
    assert "issues/1" in r.stdout and "alpha: swept" in r.stdout, r.stdout


def test_record_names_the_commit_the_clean_worktree_and_the_stored_path(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    r = _multi([a], env, **_record_env(tmp, [_finding(1)]))
    assert r.returncode == 0, r.stdout + r.stderr
    body = _bodies(env)
    sha = _git_out(a, "rev-parse", "origin/main")
    stored = str(Path(tmp, "data", "all-audits", "alpha"))
    assert f"Audited commit: {sha}" in body, body[:600]
    assert "Worktree clean: yes" in body
    assert f"Stored sweep: {stored}" in body
    assert "Audits run: dead-code" in body


def test_record_shows_a_failed_audit_with_its_error_tail_and_files_for_that_alone(
    tmp_path,
):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    r = _multi([a], env, "--only", "duplication", **_record_env(tmp, []))
    assert len(_gh_calls(env, "issue create")) == 1, r.stdout + r.stderr
    body = _bodies(env)
    assert "## Failed audits" in body, body[:600]
    failed = body.split("Failed audits", 1)[1].split("\n## ", 1)[0]
    assert "duplication" in failed and "no manifest" in failed
    assert "see /tmp/unrelated-1234/other.html" in failed, failed
    assert (
        r.returncode == 1 and "alpha: failed" in r.stdout and "issues/1" in r.stdout
    ), r.stdout


def test_a_second_record_at_the_same_commit_carries_every_audits_findings_again(
    tmp_path,
):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    out = str(Path(tmp, "out"))
    only = ("--only", "domain-drift,duplication", "--out", out)
    first = _multi([a], env, *only, **_record_env(tmp, [_finding(1)]))
    assert first.returncode == 1, first.stdout + first.stderr
    assert first.stderr == "", first.stderr
    Path(tmp, "bodies.log").write_text("")
    time.sleep(1.1)  # the sweep id is a second-resolution timestamp
    second = _multi(
        [a], env, *only, **_record_env(tmp, [_finding(1)], FAKE_GH_ISSUE_STATE="CLOSED")
    )
    assert len(_gh_calls(env, "issue create")) == 2, second.stdout + second.stderr
    body = _bodies(env)
    assert "unused helper number 1" in body.split("### domain-drift", 1)[1]


def test_record_not_filed_for_a_repo_with_no_findings_and_no_failure(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    r = _multi([a], env, **_record_env(tmp, []))
    assert r.returncode == 0, r.stdout + r.stderr
    assert _gh_calls(env, "issue create") == []
    assert "alpha: swept" in r.stdout and "issues/" not in r.stdout
    stored = str(Path(tmp, "data", "all-audits", "alpha"))
    assert Path(
        stored, next(p.name for p in Path(stored).iterdir()), "collection", "index.html"
    ).is_file()
    assert not Path(
        stored, next(p.name for p in Path(stored).iterdir()), "audit-record.json"
    ).exists()


def test_record_past_the_limit_continues_in_ordered_comments_holding_every_finding_once(
    tmp_path,
):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    rows = [_finding(n, summary=f"S{n:03d}-" + "x" * 900) for n in range(150)]
    r = _multi([a], env, **_record_env(tmp, rows))
    assert r.returncode == 0, r.stdout + r.stderr
    comments = _gh_calls(env, "issue comment")
    assert len(comments) >= 1 and all(
        c.startswith("issue comment 1 ") for c in comments
    ), comments
    parts = re.split(r"^=== (issue [^\n]*) ===\n", _bodies(env), flags=re.M)[1:]
    texts = parts[1::2]
    assert parts[0].startswith("issue create") and all(
        p.startswith("issue comment") for p in parts[2::2]
    )
    assert all(len(t) <= 65536 for t in texts), [len(t) for t in texts]
    joined = "\n".join(texts)
    for n in range(150):
        assert joined.count(f"S{n:03d}-") == 1, n
    order = [int(m) for m in re.findall(r"S(\d{3})-", joined)]
    assert order == sorted(order)


def test_repo_without_its_triage_label_is_refused_before_any_claude_starts(tmp_path):
    tmp = str(tmp_path)
    (a, b), env = _multi_fixture(tmp, ["alpha", "beta"])
    r = _multi([a, b], env, FAKE_GH_LABELS='[{"name":"bug"}]')
    assert "alpha: refused (label `needs-triage` is missing" in r.stdout, (
        r.stdout + r.stderr
    )
    assert "beta: refused (label `needs-triage` is missing" in r.stdout
    assert not Path(env["FAKE_CLAUDE_STARTS"]).exists()
    assert _gh_calls(env, "label create") == []
    # Only the pass's own page is stored: no sweep of either repo.
    assert sorted(p.name for p in Path(tmp, "data", "all-audits").iterdir()) == [
        "multi"
    ]


def test_stored_sweep_records_the_issue_number(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    r = _multi(
        [a],
        env,
        **_record_env(
            tmp,
            [_finding(1)],
            FAKE_GH_ISSUE_URL="https://github.com/caneff/alpha/issues/42",
        ),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    rec = _stored_record(tmp, "alpha")
    assert (
        rec["issue"] == 42 and rec["url"] == "https://github.com/caneff/alpha/issues/42"
    ), rec
    assert "https://github.com/caneff/alpha/issues/42" in r.stdout


def _first_sweep_then(tmp, env, repo, url):
    r = _multi([repo], env, **_record_env(tmp, [_finding(1)], FAKE_GH_ISSUE_URL=url))
    assert r.returncode == 0, r.stdout + r.stderr
    base = str(Path(tmp, "data", "all-audits", Path(repo).name))
    Path(base, next(p.name for p in Path(base).iterdir())).rename(
        str(Path(base, "20200101-000000"))
    )
    Path(env["FAKE_CLAUDE_STARTS"]).unlink()
    Path(tmp, "bodies.log").unlink()
    Path(env["FAKE_GH_LOG"]).write_text("")


def test_open_earlier_record_means_no_sweep_and_triage_pending_with_the_link(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    url = "https://github.com/caneff/alpha/issues/42"
    _first_sweep_then(tmp, env, a, url)
    r = _multi([a], env, **_record_env(tmp, [_finding(1)], FAKE_GH_ISSUE_STATE="OPEN"))
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"alpha: triage pending ({url})" in r.stdout, r.stdout
    assert not Path(env["FAKE_CLAUDE_STARTS"]).exists()
    assert any(c.startswith("issue view 42") for c in _gh_calls(env, "issue view")), (
        _gh_calls(env, "issue view")
    )
    assert _gh_calls(env, "issue create") == []


def test_closed_earlier_record_is_swept_normally(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    _first_sweep_then(tmp, env, a, "https://github.com/caneff/alpha/issues/42")
    r = _multi(
        [a],
        env,
        **_record_env(
            tmp,
            [_finding(1)],
            FAKE_GH_ISSUE_STATE="CLOSED",
            FAKE_GH_ISSUE_URL="https://github.com/caneff/alpha/issues/43",
        ),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "triage pending" not in r.stdout and "alpha: swept" in r.stdout, r.stdout
    assert Path(env["FAKE_CLAUDE_STARTS"]).exists()
    assert "issues/42" not in _bodies(env)


def test_force_sweeps_a_pending_repo_and_the_new_record_names_the_open_one(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    url = "https://github.com/caneff/alpha/issues/42"
    _first_sweep_then(tmp, env, a, url)
    r = _multi(
        [a],
        env,
        "--force",
        **_record_env(
            tmp,
            [_finding(1)],
            FAKE_GH_ISSUE_STATE="OPEN",
            FAKE_GH_ISSUE_URL="https://github.com/caneff/alpha/issues/43",
        ),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert Path(env["FAKE_CLAUDE_STARTS"]).exists() and "triage pending" not in r.stdout
    assert f"Earlier open audit record: {url}" in _bodies(env), _bodies(env)


def test_unanswerable_earlier_record_check_refuses_the_repo_and_starts_nothing(
    tmp_path,
):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    _first_sweep_then(tmp, env, a, "https://github.com/caneff/alpha/issues/42")
    r = _multi([a], env, **_record_env(tmp, [_finding(1)], FAKE_GH_ISSUE_STATE="BOGUS"))
    assert "alpha: refused (earlier record check failed" in r.stdout, (
        r.stdout + r.stderr
    )
    assert not Path(env["FAKE_CLAUDE_STARTS"]).exists()


def test_aborted_model_with_no_logs_dir_names_only_the_reason(tmp_path, monkeypatch):
    """`Path("")` is the current directory, so without the `logs and` guard its
    files would be read as logs and their tails glued onto the failure."""
    (tmp_path / "stray.log").write_text("not a sweep log\n")
    monkeypatch.chdir(tmp_path)
    model = sweep_record.aborted_model("sid", "sha", True, "/stored", "boom", "")
    assert model.failed == {"the sweep": "boom"}, model.failed


def test_a_sweep_stopped_by_the_guard_still_files_a_failure_record(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    r = _multi([a], env, **_record_env(tmp, [], FAKE_CLAUDE_GUARD="1"))
    assert (
        r.returncode == 1
        and "alpha: failed (sweep stopped before collecting: exit 1)" in r.stdout
    ), r.stdout
    assert len(_gh_calls(env, "issue create")) == 1, r.stdout + r.stderr
    failed = _bodies(env).split("## Failed audits", 1)[1]
    assert "the sweep failed" in failed and "disable-model-invocation" in failed, (
        failed[:600]
    )


def test_a_failed_continuation_comment_keeps_every_chunk_and_names_the_unposted_ones(
    tmp_path,
):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    rows = [_finding(n, summary=f"S{n:03d}-" + "x" * 900) for n in range(150)]
    r = _multi([a], env, **_record_env(tmp, rows, FAKE_GH_COMMENT_EXIT="1"))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "is missing continuation comments audit-record-1.md" in r.stdout, r.stdout
    (stored,) = _stored_sweeps(tmp, "alpha")
    rec = json.loads(Path(stored, "audit-record.json").read_text())
    chunks = sorted(
        f
        for f in (p.name for p in Path(stored).iterdir())
        if re.fullmatch(r"audit-record-\d+\.md", f)
    )
    assert rec["issue"] == 1 and rec["unposted"] == chunks[1:] and len(chunks) >= 2, (
        rec,
        chunks,
    )
    joined = "".join(Path(stored, c).read_text() for c in chunks)
    assert all(joined.count(f"S{n:03d}-") == 1 for n in range(150))


def _origin_default_with(monkeypatch, tmp_path, worktree, checkout=None):
    """Run `_sweep_origin_default` with git stubbed to a `main` default branch, `worktree`
    standing in for `shellcmd.scratch_worktree` and `checkout` for the body."""
    monkeypatch.setattr(shellcmd, "git", lambda *a, **k: None)
    monkeypatch.setattr(shellcmd, "default_branch", lambda repo: "main")
    monkeypatch.setattr(shellcmd, "scratch_worktree", worktree)
    if checkout:
        monkeypatch.setattr(sweep_record, "_sweep_checkout", checkout)
    return lambda: sweep_record._sweep_origin_default(
        "/repo", "o/repo", str(tmp_path / "run"), "sid", None, False, backend="claude"
    )


def test_a_worktree_that_cannot_be_added_is_a_failed_outcome_naming_the_branch(
    monkeypatch, tmp_path
):
    @contextlib.contextmanager
    def add_fails(repo, rev, path):
        raise shellcmd.CmdError("boom")
        yield

    run = _origin_default_with(monkeypatch, tmp_path, add_fails)
    outcome = run()
    assert outcome.status == "failed", outcome
    assert "git worktree add main failed: boom" in outcome.reason, outcome


def test_a_command_failing_after_the_worktree_was_added_is_raised_not_reported_as_the_add(
    monkeypatch, tmp_path
):
    @contextlib.contextmanager
    def added(repo, rev, path):
        yield path

    def body_fails(*args):
        raise shellcmd.CmdError("body failed")

    run = _origin_default_with(monkeypatch, tmp_path, added, body_fails)
    with pytest.raises(shellcmd.CmdError, match="body failed"):
        run()


def test_record_names_exit_137_for_a_claude_audit(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    r = _multi(
        [a],
        env,
        **_record_env(tmp, [_finding(1)], FAKE_CLAUDE_EXIT_DEAD_CODE="137"),
    )
    assert len(_gh_calls(env, "issue create")) == 1, r.stdout + r.stderr
    failed = _bodies(env).split("Failed audits", 1)[1].split("\n## ", 1)[0]
    assert "dead-code" in failed and "exit 137" in failed, failed
    assert "no manifest" not in failed, failed
