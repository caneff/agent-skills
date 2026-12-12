import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / ".." / "implement-spec"))
import frontier
import tracker


def issue(n, labels=(), **extra):
    return {
        "number": n,
        "title": f"t{n}",
        "state": "open",
        "body": "",
        "assignees": [],
        "labels": [{"name": x} for x in labels],
        **extra,
    }


def test_labels_reads_names_from_a_rest_or_view_issue():
    assert tracker.labels(issue(1, ["a", "b"])) == {"a", "b"}
    assert tracker.labels(issue(1)) == set()


@pytest.mark.parametrize(
    "bad",
    [{}, {"labels": None}, {"labels": "a"}, {"labels": [{"id": 1}]}],
    ids=["absent", "null", "string", "nameless"],
)
def test_labels_refuses_an_issue_that_does_not_say_its_labels(bad):
    with pytest.raises(tracker.TrackerError, match="labels"):
        tracker.labels(bad)


def test_memory_tracker_lists_open_issues_by_label():
    t = tracker.MemoryTracker(
        [issue(1, ["x"]), issue(2, ["y"]), issue(3, ["x"], state="closed")]
    )
    assert [i["number"] for i in t.issues("x")] == [1]
    assert t.claimed() == []


def test_claimed_is_the_in_progress_label():
    t = tracker.MemoryTracker(
        [issue(1, ["in-progress"]), issue(2, ["ready-for-agent"])]
    )
    assert [i["number"] for i in t.claimed()] == [1]


def test_memory_tracker_records_comments_and_merges():
    t = tracker.MemoryTracker([issue(1)], viewer="me")
    t.comment(1, "hi")
    t.merge(9, "abc")
    assert (
        t.comments == [(1, "hi")]
        and t.merges == [(9, "abc")]
        and t.viewer_login() == "me"
    )


def test_memory_tracker_parent_and_state_and_prs():
    t = tracker.MemoryTracker(
        [issue(1, parent=2), issue(2)], prs=[{"number": 5, "url": "u", "head": "b"}]
    )
    assert t.parent_link(issue(1))["number"] == 2
    assert t.parent_link(issue(2)) is None
    assert t.state(2) == "open" and t.state(99) is None
    assert t.open_prs("b") == [{"number": 5, "url": "u", "baseRefName": None}]
    assert t.open_prs("zzz") == []


def test_memory_tracker_unreadable_things_raise_like_gh():
    t = tracker.MemoryTracker([issue(1)], broken={"claimed": "gh down"})
    with pytest.raises(tracker.TrackerError, match="gh down"):
        t.claimed()


# The gh adapter, driven through a fake `gh` binary on PATH (the one contract test).
@pytest.fixture
def fake_gh(tmp_path, monkeypatch):
    log = tmp_path / "calls"
    script = tmp_path / "gh"
    script.write_text(
        "#!/usr/bin/env python3\nimport json, os, sys\n"
        f"open({str(log)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "a = sys.argv[1:]\n"
        "if os.environ.get('FAKE_GH_FAIL'):\n    sys.stderr.write('boom'); sys.exit(1)\n"
        "if a[:2] == ['pr', 'list']:\n    print(json.dumps([{'number': 5, 'url': 'u'}]))\n"
        "elif a[:2] == ['api', 'user']:\n    print('me')\n"
        "elif a[:2] == ['api', '--paginate']:\n    print(json.dumps([[{'number': 1, 'labels': []}]]))\n"
        "elif a[:2] == ['issue', 'comment']:\n    pass\n"
        "elif a[:2] == ['pr', 'merge']:\n    pass\n"
    )
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    return lambda: [json.loads(x) for x in log.read_text().splitlines()]


def test_gh_adapter_contract(fake_gh):
    t = tracker.GhTracker("o/r")
    assert [i["number"] for i in t.claimed()] == [1]
    assert t.open_prs("b") == [{"number": 5, "url": "u"}]
    assert t.viewer_login() == "me"
    t.comment(1, "hello")
    t.merge(5, "abc")
    calls = fake_gh()
    assert any("labels=in-progress" in c[-1] for c in calls)
    assert ["issue", "comment", "1", "--repo", "o/r", "--body", "hello"] in calls
    assert [
        "pr",
        "merge",
        "5",
        "--repo",
        "o/r",
        "--squash",
        "--match-head-commit",
        "abc",
    ] in calls


def test_gh_adapter_failure_is_a_tracker_error(fake_gh, monkeypatch):
    monkeypatch.setenv("FAKE_GH_FAIL", "1")
    with pytest.raises(tracker.TrackerError, match="boom"):
        tracker.GhTracker("o/r").claimed()
    with pytest.raises(tracker.TrackerError):
        tracker.GhTracker("o/r").viewer_login()


# -- the operations #1786's callers need (spec #1730) --------------------------------------------


def test_memory_tracker_answers_pr_and_issue_views_runs_logs_and_comments():
    t = tracker.MemoryTracker(
        [issue(1, body="b", comments=[{"body": "c"}])],
        pr_views={7: {"mergeStateStatus": "CLEAN"}},
        pr_comments={7: ["selector: x"]},
        runs=[{"databaseId": 9, "status": "completed"}],
        logs={9: "FAIL a"},
    )
    assert t.issue_view(1, "body,comments") == {
        "body": "b",
        "comments": [{"body": "c"}],
    }
    assert t.pr_view(7, "mergeStateStatus") == {"mergeStateStatus": "CLEAN"}
    assert t.pr_comments(7) == ["selector: x"]
    assert t.runs("ci.yml", "main") == [{"databaseId": 9, "status": "completed"}]
    assert t.run_failed_log(9) == "FAIL a"


def test_rerun_failed_asks_gh_for_the_failed_jobs_only():
    calls = []
    tracker.GhTracker("o/r", run=lambda args: calls.append(args) or "").rerun_failed(5)
    assert calls == [["run", "rerun", "5", "--repo", "o/r", "--failed"]]


def test_memory_tracker_creates_an_issue_and_hands_back_its_url():
    t = tracker.MemoryTracker([issue(4)], repo="o/r")
    url = t.create_issue("title", "body", ["bug"])
    assert url == "https://github.com/o/r/issues/5"
    assert [i["number"] for i in t.issues("bug")] == [5]


@pytest.mark.parametrize(
    "call",
    [
        lambda t: t.issue_view(99, "body"),
        lambda t: t.pr_view(99, "state"),
        lambda t: t.pr_comments(99),
        lambda t: t.run_failed_log(99),
    ],
    ids=["issue_view", "pr_view", "pr_comments", "run_log"],
)
def test_memory_tracker_refuses_what_it_holds_nothing_for(call):
    with pytest.raises(tracker.TrackerError):
        call(tracker.MemoryTracker())


def test_memory_tracker_open_prs_name_their_base():
    t = tracker.MemoryTracker(
        prs=[{"number": 5, "url": "u", "head": "b", "base": "spec-3"}]
    )
    assert t.open_prs("b") == [{"number": 5, "url": "u", "baseRefName": "spec-3"}]


@pytest.fixture
def scripted_gh(tmp_path, monkeypatch):
    """A `gh` that logs its argv and prints FAKE_GH_OUT, so each adapter call's command line is
    read and a reply of the wrong shape can be fed to it."""
    log = tmp_path / "calls"
    script = tmp_path / "gh"
    script.write_text(
        "#!/usr/bin/env python3\nimport os, sys, json\n"
        f"open({str(log)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "sys.stdout.write(os.environ.get('FAKE_GH_OUT', ''))\n"
    )
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    return lambda: [json.loads(x) for x in log.read_text().splitlines()]


def test_gh_adapter_reads_views_runs_logs_comments_and_creates_issues(
    scripted_gh, monkeypatch
):
    t = tracker.GhTracker("o/r")
    monkeypatch.setenv("FAKE_GH_OUT", '{"body": "b", "comments": []}')
    assert t.issue_view(3, "body,comments") == {"body": "b", "comments": []}
    monkeypatch.setenv("FAKE_GH_OUT", '{"state": "OPEN"}')
    assert t.pr_view("7", "state") == {"state": "OPEN"}
    monkeypatch.setenv("FAKE_GH_OUT", '{"comments": [{"body": "x"}, {"body": null}]}')
    assert t.pr_comments(7) == ["x", ""]
    monkeypatch.setenv("FAKE_GH_OUT", '[{"databaseId": 1}]')
    assert t.runs("ci.yml", "main") == [{"databaseId": 1}]
    monkeypatch.setenv("FAKE_GH_OUT", "FAIL a\n")
    assert t.run_failed_log(1) == "FAIL a"
    monkeypatch.setenv("FAKE_GH_OUT", "https://github.com/o/r/issues/9\n")
    assert (
        t.create_issue("t", "b", ["bug", "ready-for-agent"])
        == "https://github.com/o/r/issues/9"
    )
    calls = scripted_gh()
    assert ["issue", "view", "3", "--repo", "o/r", "--json", "body,comments"] in calls
    assert ["pr", "view", "7", "--repo", "o/r", "--json", "state"] in calls
    assert [
        "issue",
        "create",
        "--repo",
        "o/r",
        "--title",
        "t",
        "--body",
        "b\n\n" + NONE_SECTION,
        "--label",
        "bug",
        "--label",
        "ready-for-agent",
    ] in calls
    assert any(
        c[:3] == ["run", "list", "--repo"] and "--event" in c and "schedule" in c
        for c in calls
    )


@pytest.mark.parametrize(
    "call, reply",
    [
        (lambda t: t.issue_view(1, "body"), "[1, 2]"),
        (lambda t: t.pr_view(1, "state"), "[1, 2]"),
        (lambda t: t.pr_comments(1), '{"comments": "x"}'),
        (lambda t: t.runs("w", "main"), '{"a": 1}'),
    ],
    ids=["issue_view", "pr_view", "pr_comments", "runs"],
)
def test_gh_adapter_refuses_a_reply_of_the_wrong_shape(
    scripted_gh, monkeypatch, call, reply
):
    monkeypatch.setenv("FAKE_GH_OUT", reply)
    with pytest.raises(tracker.TrackerError):
        call(tracker.GhTracker("o/r"))


def test_gh_adapter_refuses_an_empty_run_log_and_an_issue_url_it_cannot_read(
    scripted_gh, monkeypatch
):
    monkeypatch.setenv("FAKE_GH_OUT", "")
    with pytest.raises(tracker.TrackerError, match="no log"):
        tracker.GhTracker("o/r").run_failed_log(1)
    with pytest.raises(tracker.TrackerError, match="no URL"):
        tracker.GhTracker("o/r").create_issue("t", "b", [])


def test_search_prs_hands_back_the_rows_and_refuses_unreadable_output(
    scripted_gh, monkeypatch
):
    monkeypatch.setenv("FAKE_GH_OUT", '[{"repository": {"nameWithOwner": "a/b"}}]')
    assert tracker.GhTracker().search_prs("2026-01-01", 5) == [
        {"repository": {"nameWithOwner": "a/b"}}
    ]
    monkeypatch.setenv("FAKE_GH_OUT", "not json")
    with pytest.raises(tracker.TrackerError, match=r"JSONDecodeError.*not json"):
        tracker.GhTracker().search_prs("2026-01-01", 5)


def test_every_gh_adapter_call_goes_through_its_run_seam():
    calls = []

    def run(args):
        calls.append(args)
        return "me\n" if args[:2] == ["api", "user"] else "x\n"

    t = tracker.GhTracker("o/r", run=run)
    t.comment(1, "hi")
    t.merge(5, "abc")
    assert t.viewer_login() == "me"
    assert t.run_failed_log(9) == "x"
    assert t.create_issue("t", "b", []) == "x"
    assert [c[:2] for c in calls] == [
        ["issue", "comment"],
        ["pr", "merge"],
        ["api", "user"],
        ["run", "view"],
        ["issue", "create"],
    ]


def test_gh_adapter_refuses_empty_output_where_it_asked_for_pages(
    scripted_gh, monkeypatch
):
    monkeypatch.setenv("FAKE_GH_OUT", "")
    with pytest.raises(tracker.TrackerError, match="pages"):
        tracker.GhTracker("o/r").native_blockers({"number": 2})
    monkeypatch.setenv("FAKE_GH_OUT", "[[]]")
    assert tracker.GhTracker("o/r").native_blockers({"number": 2}) == []


def recording(answers=None):
    calls = []

    def run(args, **kw):
        calls.append((list(args), kw))
        return (answers or {}).get(args[0], "")

    return calls, run


def test_relabel_edits_labels_and_assignee_in_one_call():
    calls, run = recording()
    tracker.GhTracker("o/r", run=run).relabel(
        7, add=["ready-for-agent"], remove=["in-progress"], unassign="@me"
    )
    assert calls[0][0] == [
        "issue",
        "edit",
        "7",
        "--repo",
        "o/r",
        "--remove-label",
        "in-progress",
        "--add-label",
        "ready-for-agent",
        "--remove-assignee",
        "@me",
    ]


def test_memory_relabel_moves_labels_and_drops_the_assignee():
    t = tracker.MemoryTracker(
        [issue(7, ["in-progress", "x"], assignees=[{"login": "me"}, {"login": "z"}])]
    )
    t.relabel(7, add=["ready-for-agent"], remove=["in-progress"], unassign="me")
    assert tracker.labels(t.issue(7)) == {"x", "ready-for-agent"}
    assert t.issue(7)["assignees"] == [{"login": "z"}]
    with pytest.raises(tracker.TrackerError, match="404"):
        t.relabel(99, add=[], remove=[])


def test_closed_events_are_the_closed_events_of_every_page():
    pages = json.dumps(
        [
            [{"event": "labeled"}, {"event": "closed", "commit_id": "a"}],
            [{"event": "closed", "commit_id": None}],
        ]
    )
    calls, run = recording({"api": pages})
    assert tracker.GhTracker("o/r", run=run).closed_events(5) == [
        {"event": "closed", "commit_id": "a"},
        {"event": "closed", "commit_id": None},
    ]
    assert calls[0][0] == ["api", "--paginate", "--slurp", "repos/o/r/issues/5/events"]
    with pytest.raises(tracker.TrackerError, match="pages"):
        tracker.GhTracker("o/r", run=recording({"api": ""})[1]).closed_events(5)


def test_memory_closed_events_come_from_the_issue_and_none_is_an_empty_answer():
    t = tracker.MemoryTracker(
        [
            issue(
                5, events=[{"event": "labeled"}, {"event": "closed", "commit_id": "a"}]
            ),
            issue(6),
        ]
    )
    assert t.closed_events(5) == [{"event": "closed", "commit_id": "a"}]
    assert t.closed_events(6) == []
    with pytest.raises(tracker.TrackerError, match="404"):
        t.closed_events(9)


def test_repo_identity_reads_the_checkouts_owner_and_name():
    calls, run = recording({"repo": '{"owner": {"login": "caneff"}, "name": "r"}'})
    assert tracker.GhTracker(run=run).repo_identity("/x/r") == ("caneff", "r")
    assert calls[0] == (["repo", "view", "--json", "owner,name"], {"cwd": "/x/r"})
    for bad in ("", "[]", '{"owner": {}, "name": "r"}', "not json"):
        with pytest.raises(tracker.TrackerError):
            tracker.GhTracker(run=recording({"repo": bad})[1]).repo_identity("/x/r")
    assert tracker.MemoryTracker(identity=("caneff", "r")).repo_identity("/any") == (
        "caneff",
        "r",
    )


def test_label_names_lists_the_repos_labels():
    calls, run = recording({"label": '[{"name": "a"}, {"name": "b"}]'})
    assert tracker.GhTracker("o/r", run=run).label_names() == {"a", "b"}
    assert calls[0][0] == [
        "label",
        "list",
        "--repo",
        "o/r",
        "--limit",
        "1000",
        "--json",
        "name",
    ]
    with pytest.raises(tracker.TrackerError):
        tracker.GhTracker(
            "o/r", run=recording({"label": '{"name": "a"}'})[1]
        ).label_names()
    assert tracker.MemoryTracker([], labels_defined=["x"]).label_names() == {"x"}


def test_open_issues_carries_the_chosen_fields_and_the_limit():
    calls, run = recording({"issue": '[{"number": 1, "body": "b"}]'})
    assert tracker.GhTracker("o/r", run=run).open_issues("number,body", 50) == [
        {"number": 1, "body": "b"}
    ]
    assert calls[0][0] == [
        "issue",
        "list",
        "--repo",
        "o/r",
        "--state",
        "open",
        "--limit",
        "50",
        "--json",
        "number,body",
    ]
    with pytest.raises(tracker.TrackerError, match="list"):
        tracker.GhTracker("o/r", run=recording({"issue": "{}"})[1]).open_issues(
            "number", 5
        )
    t = tracker.MemoryTracker([issue(1, body="x"), issue(2, state="closed"), issue(3)])
    assert t.open_issues("number,body", 10) == [
        {"number": 1, "body": "x"},
        {"number": 3, "body": ""},
    ]
    assert len(t.open_issues("number", 1)) == 1


def test_create_issue_and_comment_can_read_their_body_from_a_file(tmp_path):
    calls, run = recording({"issue": "https://github.com/o/r/issues/4\n"})
    t = tracker.GhTracker("o/r", run=run)
    (tmp_path / "g.md").write_text("gh body")
    assert (
        t.create_issue_from_file("T", str(tmp_path / "g.md"), ["l"])
        == "https://github.com/o/r/issues/4"
    )
    t.comment_from_file(4, "/c.md")
    assert calls[0][0] == [
        "issue",
        "create",
        "--repo",
        "o/r",
        "--title",
        "T",
        "--body",
        "gh body\n\n" + NONE_SECTION,
        "--label",
        "l",
    ]
    assert calls[1][0] == [
        "issue",
        "comment",
        "4",
        "--repo",
        "o/r",
        "--body-file",
        "/c.md",
    ]
    (tmp_path / "b.md").write_text("body")
    (tmp_path / "c.md").write_text("more")
    m = tracker.MemoryTracker([issue(1)])
    assert m.create_issue_from_file("T", str(tmp_path / "b.md"), ["l"]).endswith(
        "/issues/2"
    )
    assert m.issue(2)["body"] == "body\n\n" + NONE_SECTION
    m.comment_from_file(2, str(tmp_path / "c.md"))
    assert m.comments == [(2, "more")]
    with pytest.raises(tracker.TrackerError, match=r"b\.md"):
        m.create_issue_from_file("T", str(tmp_path / "nope" / "b.md"), [])


def test_a_memory_comment_reads_back_through_issue_view():
    t = tracker.MemoryTracker([issue(1)])
    t.comment(1, "first")
    t.comment(1, "second")
    got = t.issue_view(1, "comments")["comments"]
    assert [c["body"] for c in got] == ["first", "second"]
    assert all(c["author"]["login"] == "me" and c["createdAt"] for c in got)
    assert t.comments == [(1, "first"), (1, "second")]


def test_repo_identity_refuses_an_owner_or_name_that_is_not_a_string():
    for bad in (
        '{"owner": {"login": null}, "name": "r"}',
        '{"owner": {"login": "c"}, "name": 5}',
    ):
        with pytest.raises(tracker.TrackerError, match="owner and a repo"):
            tracker.GhTracker(run=recording({"repo": bad})[1]).repo_identity("/x/r")


def test_create_issue_from_file_refuses_a_gh_that_prints_no_url(tmp_path):
    (tmp_path / "b.md").write_text("b")
    with pytest.raises(tracker.TrackerError, match="no URL"):
        tracker.GhTracker(
            "o/r", run=recording({"issue": "\n"})[1]
        ).create_issue_from_file("T", str(tmp_path / "b.md"), [])


def test_closed_events_refuse_a_page_with_a_malformed_event():
    pages = json.dumps([[{"event": "closed", "commit_id": "a"}, "oops"]])
    with pytest.raises(tracker.TrackerError, match="malformed"):
        tracker.GhTracker("o/r", run=recording({"api": pages})[1]).closed_events(5)


def test_memory_comments_are_stamped_in_posting_order():
    t = tracker.MemoryTracker([issue(1)])
    for body in ("a", "b", "c"):
        t.comment(1, body)
    stamps = [c["createdAt"] for c in t.issue_view(1, "comments")["comments"]]
    assert stamps == sorted(stamps) and len(set(stamps)) == 3


def test_memory_tracker_answers_workflow_texts_and_can_break():
    assert tracker.MemoryTracker(workflows=["on: push"]).workflow_texts() == [
        "on: push"
    ]
    with pytest.raises(tracker.TrackerError, match="boom"):
        tracker.MemoryTracker(broken={"workflow_texts": "boom"}).workflow_texts()


def test_gh_adapter_reads_workflow_files_and_treats_only_a_404_as_none(monkeypatch):
    seen = []

    def run(args, cwd=None):
        seen.append(args)
        if args[-1].endswith("contents/.github/workflows"):
            return json.dumps(
                [
                    {
                        "type": "file",
                        "name": "ci.yml",
                        "path": ".github/workflows/ci.yml",
                    },
                    {
                        "type": "file",
                        "name": "README.md",
                        "path": ".github/workflows/README.md",
                    },
                    {"type": "dir", "name": "x.yml", "path": ".github/workflows/x.yml"},
                ]
            )
        return "on: pull_request\n"

    assert tracker.GhTracker("o/r", run=run).workflow_texts() == ["on: pull_request\n"]

    def missing(args, cwd=None):
        if args[-1].endswith("contents/.github/workflows"):
            raise tracker.TrackerError("gh api x: gh: Not Found (HTTP 404)")
        return json.dumps({"full_name": "o/r"})

    assert tracker.GhTracker("o/r", run=missing).workflow_texts() == []

    def denied(args, cwd=None):
        raise tracker.TrackerError("gh: rate limited (HTTP 403)")

    with pytest.raises(tracker.TrackerError, match="403"):
        tracker.GhTracker("o/r", run=denied).workflow_texts()


@pytest.mark.parametrize("repo", ["o/svc404", "team404/r"])
def test_gh_adapter_does_not_read_a_404_from_the_repo_name(repo):
    def denied(args, cwd=None):
        if args[-1].endswith("contents/.github/workflows"):
            raise tracker.TrackerError(
                f"gh api repos/{repo}/contents/.github/workflows: gh: rate limited (HTTP 403)"
            )
        return json.dumps(
            {"full_name": repo}
        )  # the repo itself answers: only the status can tell this is no 404

    with pytest.raises(tracker.TrackerError, match="403"):
        tracker.GhTracker(repo, run=denied).workflow_texts()


def test_gh_adapter_raises_when_the_whole_repo_is_a_404():
    def run(args, cwd=None):
        raise tracker.TrackerError(f"gh {' '.join(args)}: gh: Not Found (HTTP 404)")

    with pytest.raises(tracker.TrackerError, match="404"):
        tracker.GhTracker("o/private", run=run).workflow_texts()


def test_gh_adapter_raises_on_a_workflow_entry_with_no_path():
    def run(args, cwd=None):
        return json.dumps([{"type": "file", "name": "ci.yml"}])

    with pytest.raises(tracker.TrackerError, match="no path"):
        tracker.GhTracker("o/r", run=run).workflow_texts()


def note_gh(comments):
    """A `run` seam answering the viewer and one page of `comments`, recording every call."""
    calls = []

    def run(args, **kw):
        calls.append(list(args))
        if args[:2] == ["api", "user"]:
            return "me\n"
        if args[:2] == ["api", "--paginate"]:
            return json.dumps([comments])
        return ""

    return calls, run


def test_upsert_comment_edits_the_viewers_own_latest_note_with_the_prefix():
    calls, run = note_gh(
        [
            {"id": 1, "user": {"login": "me"}, "body": "deferred: old"},
            {"id": 2, "user": {"login": "other"}, "body": "deferred: theirs"},
            {"id": 3, "user": {"login": "me"}, "body": "selector: listed"},
            {"id": 4, "user": {"login": "me"}, "body": "deferred: older still"},
            {"id": 5, "user": {"login": "me"}, "body": "a later note of the viewer's"},
        ]
    )
    tracker.GhTracker("o/r", run=run).upsert_comment(7, "deferred:", "deferred: new")
    assert calls[1] == ["api", "--paginate", "--slurp", "repos/o/r/issues/7/comments"]
    assert calls[-1] == [
        "api",
        "-X",
        "PATCH",
        "repos/o/r/issues/comments/4",
        "-f",
        "body=deferred: new",
    ]
    assert len(calls) == 3


def test_upsert_comment_posts_when_the_viewer_has_no_such_note():
    calls, run = note_gh(
        [{"id": 2, "user": {"login": "other"}, "body": "deferred: theirs"}]
    )
    tracker.GhTracker("o/r", run=run).upsert_comment(7, "deferred:", "deferred: new")
    assert calls[-1] == [
        "issue",
        "comment",
        "7",
        "--repo",
        "o/r",
        "--body",
        "deferred: new",
    ]


def test_upsert_comment_refuses_a_comment_list_it_cannot_read():
    with pytest.raises(tracker.TrackerError):
        tracker.GhTracker("o/r", run=note_gh(["not a comment"])[1]).upsert_comment(
            7, "deferred:", "x"
        )
    for bad in (
        {"user": {"login": "me"}, "body": "deferred: x"},
        {"id": 1, "user": "me", "body": "deferred: x"},
        {"id": 1, "user": {"login": "me"}, "body": None},
    ):
        with pytest.raises(tracker.TrackerError):
            tracker.GhTracker("o/r", run=note_gh([bad])[1]).upsert_comment(
                7, "deferred:", "x"
            )


def test_memory_upsert_comment_replaces_its_note_in_place_and_posts_the_first():
    t = tracker.MemoryTracker([issue(1)])
    t.upsert_comment(1, "deferred:", "deferred: a")
    t.comment(1, "other")
    t.upsert_comment(1, "deferred:", "deferred: b")
    assert t.comments == [(1, "deferred: b"), (1, "other")]
    assert [c["body"] for c in t.issue_view(1, "comments")["comments"]] == [
        "deferred: b",
        "other",
    ]


# --- every filed ticket ends with a `## Blocked by` section (#2037, `/file-ticket`'s contract) ---

NONE_SECTION = "## Blocked by\n\n- None \u2014 can start immediately.\n"


def read_by_frontier(body):
    """`(references, why)` the frontier reader makes of `body`; a body it cannot read as one
    declaration raises, so a test cannot pass on silence."""
    section = frontier.blocked_by_section(body)
    assert section is not None and section is not frontier.AMBIGUOUS, body
    return frontier.section_blockers(section)


def filed_bodies(tmp_path, blockers=(), body="what it is\n", by_file=False):
    """Every call gh would see when `body` is filed through a `GhTracker` of `o/r`."""
    calls, run = recording({"issue": "https://github.com/o/r/issues/9\n"})
    t = tracker.GhTracker("o/r", run=run)
    if by_file:
        path = tmp_path / "body.md"
        path.write_text(body, encoding="utf-8")
        t.create_issue_from_file("t", str(path), ["bug"], blockers=blockers)
    else:
        t.create_issue("t", body, ["bug"], blockers=blockers)
    return [c[0] for c in calls]


@pytest.mark.parametrize(
    "by_file", [False, True], ids=["create_issue", "create_issue_from_file"]
)
def test_a_filed_body_with_no_blockers_ends_with_none_and_reads_as_resolved(
    tmp_path, by_file
):
    calls = filed_bodies(tmp_path, by_file=by_file)
    created = next(c for c in calls if c[:2] == ["issue", "create"])
    body = created[created.index("--body") + 1]
    assert body == "what it is\n\n" + NONE_SECTION, body
    assert read_by_frontier(body) == ([], None)
    assert [c for c in calls if "--add-blocked-by" in c] == []


@pytest.mark.parametrize(
    "by_file", [False, True], ids=["create_issue", "create_issue_from_file"]
)
def test_filed_blockers_are_listed_and_get_a_native_edge_each(tmp_path, by_file):
    calls = filed_bodies(tmp_path, blockers=[7, "o/other#3"], by_file=by_file)
    created = next(c for c in calls if c[:2] == ["issue", "create"])
    body = created[created.index("--body") + 1]
    assert body.endswith("## Blocked by\n\n- #7\n- o/other#3\n"), body
    assert read_by_frontier(body)[0] == [7]
    edges = [c for c in calls if "--add-blocked-by" in c]
    assert edges == [
        ["issue", "edit", "9", "--repo", "o/r", "--add-blocked-by", "7"],
        [
            "issue",
            "edit",
            "9",
            "--repo",
            "o/r",
            "--add-blocked-by",
            "https://github.com/o/other/issues/3",
        ],
    ], edges
    assert calls.index(edges[0]) > calls.index(created), calls


def test_a_body_that_declares_blockers_is_not_given_a_second_section(tmp_path):
    declared = "intro\n\n## Blocked by\n\n- #4\n"
    calls = filed_bodies(tmp_path, body=declared)
    created = next(c for c in calls if c[:2] == ["issue", "create"])
    assert created[created.index("--body") + 1] == declared


def test_a_body_that_quotes_a_fenced_section_still_gets_its_own(tmp_path):
    quoted = "see:\n\n```\n## Blocked by\n\n- #4\n```\n"
    calls = filed_bodies(tmp_path, body=quoted)
    created = next(c for c in calls if c[:2] == ["issue", "create"])
    assert read_by_frontier(created[created.index("--body") + 1]) == ([], None)


def test_a_failed_edge_is_reported_with_the_url_and_the_ticket_stays():
    calls = []

    def run(args, **kw):
        calls.append(list(args))
        if "--add-blocked-by" in args:
            raise tracker.TrackerError("gh: HTTP 422")
        return "https://github.com/o/r/issues/9\n"

    with pytest.raises(tracker.BlockedByEdgeError) as caught:
        tracker.GhTracker("o/r", run=run).create_issue(
            "t", "b", ["bug"], blockers=[7, 8]
        )
    assert caught.value.url == "https://github.com/o/r/issues/9"
    assert caught.value.failed == {"#7": "gh: HTTP 422", "#8": "gh: HTTP 422"}, (
        caught.value.failed
    )
    assert sum("--add-blocked-by" in c for c in calls) == 2, calls
    assert not isinstance(
        caught.value, tracker.TrackerError
    )  # a caller's "not filed" handler must not eat it


def test_memory_tracker_files_the_same_section_and_records_its_edges():
    t = tracker.MemoryTracker([], repo="o/r")
    t.create_issue("a", "text\n", ["ready-for-agent"])
    t.create_issue("b", "text\n", ["ready-for-agent"], blockers=[1])
    bodies = {i["number"]: i["body"] for i in t.issues("ready-for-agent")}
    assert read_by_frontier(bodies[1]) == ([], None)
    assert read_by_frontier(bodies[2]) == ([1], None)
    assert t.edges == [(2, "#1")], t.edges


def test_a_failed_memory_edge_is_reported_with_the_url():
    t = tracker.MemoryTracker([], repo="o/r", broken={"add_blocked_by:#1": "HTTP 422"})
    t.create_issue("a", "x\n", [])
    with pytest.raises(tracker.BlockedByEdgeError) as caught:
        t.create_issue("b", "x\n", [], blockers=[1])
    assert caught.value.url.endswith("/issues/2") and caught.value.failed == {
        "#1": "HTTP 422"
    }
    assert t.edges == []


@pytest.mark.parametrize(
    "blockers",
    [[True], ["nope"], ["o/r"], "12", [None]],
    ids=["bool", "word", "no-number", "bare-string", "none"],
)
def test_a_malformed_blocker_is_refused_before_anything_is_filed(blockers):
    calls, run = recording({"issue": "https://github.com/o/r/issues/9\n"})
    with pytest.raises(tracker.TrackerError, match="blocker"):
        tracker.GhTracker("o/r", run=run).create_issue("t", "b", [], blockers=blockers)
    assert calls == []


def test_a_blocker_in_this_repo_is_written_bare_however_the_caller_spelled_it():
    calls, run = recording({"issue": "https://github.com/o/r/issues/9\n"})
    tracker.GhTracker("o/r", run=run).create_issue("t", "b", [], blockers=["o/r#3"])
    body = calls[0][0][calls[0][0].index("--body") + 1]
    assert read_by_frontier(body)[0] == [3] and body.endswith("- #3\n"), body
    assert calls[1][0][-1] == "3", calls


def test_a_body_that_declares_a_section_and_is_passed_blockers_is_refused():
    calls, run = recording({"issue": "https://github.com/o/r/issues/9\n"})
    with pytest.raises(tracker.TrackerError, match="already declares"):
        tracker.GhTracker("o/r", run=run).create_issue(
            "t", "x\n\n## Blocked by\n\n- #4\n", [], blockers=[7]
        )
    assert calls == []


def test_a_section_the_frontier_reader_cannot_read_is_refused_not_filed():
    calls, run = recording({"issue": "https://github.com/o/r/issues/9\n"})
    with pytest.raises(tracker.TrackerError, match="not readable"):
        tracker.GhTracker("o/r", run=run).create_issue(
            "t", "```\nnever closed\n", [], blockers=[7]
        )
    assert calls == []


def test_declares_blocked_by_finds_frontier_without_the_test_having_put_it_on_the_path(
    monkeypatch,
):
    here = Path(tracker.__file__).resolve().parent
    spec_dir = str((here / ".." / "implement-spec").resolve())
    monkeypatch.setattr(
        sys, "path", [p for p in sys.path if str(Path(p).resolve()) != spec_dir]
    )
    monkeypatch.delitem(sys.modules, "frontier")
    assert tracker._declares_blocked_by("## Blocked by\n\n- #1\n")
    assert not tracker._declares_blocked_by("no section here\n")
