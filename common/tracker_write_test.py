"""A `Tracker`'s comment-from-file and upsert writes, and filed tickets with their blockers."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / ".." / "implement-spec"))
import frontier
import tracker
import tracker_core
import tracker_memory
from tracker_support import NONE_SECTION, issue, recording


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
    m = tracker_memory.MemoryTracker([issue(1)])
    assert m.create_issue_from_file("T", str(tmp_path / "b.md"), ["l"]).endswith(
        "/issues/2"
    )
    assert m.issue(2)["body"] == "body\n\n" + NONE_SECTION
    m.comment_from_file(2, str(tmp_path / "c.md"))
    assert m.comments == [(2, "more")]
    with pytest.raises(tracker_core.TrackerError, match=r"b\.md"):
        m.create_issue_from_file("T", str(tmp_path / "nope" / "b.md"), [])


def test_a_memory_comment_reads_back_through_issue_view():
    t = tracker_memory.MemoryTracker([issue(1)])
    t.comment(1, "first")
    t.comment(1, "second")
    got = t.issue_view(1, "comments")["comments"]
    assert [c["body"] for c in got] == ["first", "second"]
    assert all(c["author"]["login"] == "me" and c["createdAt"] for c in got)
    assert t.comments == [(1, "first"), (1, "second")]


def test_create_issue_from_file_refuses_a_gh_that_prints_no_url(tmp_path):
    (tmp_path / "b.md").write_text("b")
    with pytest.raises(tracker_core.TrackerError, match="no URL"):
        tracker.GhTracker(
            "o/r", run=recording({"issue": "\n"})[1]
        ).create_issue_from_file("T", str(tmp_path / "b.md"), [])


def test_memory_comments_are_stamped_in_posting_order():
    t = tracker_memory.MemoryTracker([issue(1)])
    for body in ("a", "b", "c"):
        t.comment(1, body)
    stamps = [c["createdAt"] for c in t.issue_view(1, "comments")["comments"]]
    assert stamps == sorted(stamps) and len(set(stamps)) == 3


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
    with pytest.raises(tracker_core.TrackerError):
        tracker.GhTracker("o/r", run=note_gh(["not a comment"])[1]).upsert_comment(
            7, "deferred:", "x"
        )
    for bad in (
        {"user": {"login": "me"}, "body": "deferred: x"},
        {"id": 1, "user": "me", "body": "deferred: x"},
        {"id": 1, "user": {"login": "me"}, "body": None},
    ):
        with pytest.raises(tracker_core.TrackerError):
            tracker.GhTracker("o/r", run=note_gh([bad])[1]).upsert_comment(
                7, "deferred:", "x"
            )


def test_memory_upsert_comment_replaces_its_note_in_place_and_posts_the_first():
    t = tracker_memory.MemoryTracker([issue(1)])
    t.upsert_comment(1, "deferred:", "deferred: a")
    t.comment(1, "other")
    t.upsert_comment(1, "deferred:", "deferred: b")
    assert t.comments == [(1, "deferred: b"), (1, "other")]
    assert [c["body"] for c in t.issue_view(1, "comments")["comments"]] == [
        "deferred: b",
        "other",
    ]


# --- every filed ticket ends with a `## Blocked by` section (#2037, `/file-ticket`'s contract) ---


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
    assert read_by_frontier(body)[0] == [7, "o/other#3"]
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
            raise tracker_core.TrackerError("gh: HTTP 422")
        return "https://github.com/o/r/issues/9\n"

    with pytest.raises(tracker_core.BlockedByEdgeError) as caught:
        tracker.GhTracker("o/r", run=run).create_issue(
            "t", "b", ["bug"], blockers=[7, 8]
        )
    assert caught.value.url == "https://github.com/o/r/issues/9"
    assert caught.value.failed == {"#7": "gh: HTTP 422", "#8": "gh: HTTP 422"}, (
        caught.value.failed
    )
    assert sum("--add-blocked-by" in c for c in calls) == 2, calls
    assert not isinstance(
        caught.value, tracker_core.TrackerError
    )  # a caller's "not filed" handler must not eat it


def test_memory_tracker_files_the_same_section_and_records_its_edges():
    t = tracker_memory.MemoryTracker([], repo="o/r")
    t.create_issue("a", "text\n", ["ready-for-agent"])
    t.create_issue("b", "text\n", ["ready-for-agent"], blockers=[1])
    bodies = {i["number"]: i["body"] for i in t.issues("ready-for-agent")}
    assert read_by_frontier(bodies[1]) == ([], None)
    assert read_by_frontier(bodies[2]) == ([1], None)
    assert t.edges == [(2, "#1")], t.edges


def test_a_failed_memory_edge_is_reported_with_the_url():
    t = tracker_memory.MemoryTracker(
        [], repo="o/r", broken={"add_blocked_by:#1": "HTTP 422"}
    )
    t.create_issue("a", "x\n", [])
    with pytest.raises(tracker_core.BlockedByEdgeError) as caught:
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
    with pytest.raises(tracker_core.TrackerError, match="blocker"):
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
    with pytest.raises(tracker_core.TrackerError, match="already declares"):
        tracker.GhTracker("o/r", run=run).create_issue(
            "t", "x\n\n## Blocked by\n\n- #4\n", [], blockers=[7]
        )
    assert calls == []


def test_a_section_the_frontier_reader_cannot_read_is_refused_not_filed():
    calls, run = recording({"issue": "https://github.com/o/r/issues/9\n"})
    with pytest.raises(tracker_core.TrackerError, match="not readable"):
        tracker.GhTracker("o/r", run=run).create_issue(
            "t", "```\nnever closed\n", [], blockers=[7]
        )
    assert calls == []


def test_with_blocked_by_finds_frontier_without_the_test_having_put_it_on_the_path(
    monkeypatch,
):
    here = Path(tracker.__file__).resolve().parent
    spec_dir = str((here / ".." / "implement-spec").resolve())
    monkeypatch.setattr(
        sys, "path", [p for p in sys.path if str(Path(p).resolve()) != spec_dir]
    )
    monkeypatch.delitem(sys.modules, "frontier")
    declared = "## Blocked by\n\n- #1\n"
    assert tracker_core.with_blocked_by(declared) == declared
    assert tracker_core.with_blocked_by("no section here\n") == (
        "no section here\n\n" + NONE_SECTION
    )
