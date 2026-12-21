"""The ticket half of the backstop, in process against a `MemoryTracker`."""

from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
import tracker_memory
from backstop_core import RED, BackstopError, Ctx, Night
from backstop_ticket import (
    Since,
    address_of,
    file_red,
    file_ticket,
    last_selector,
    listing_of,
    open_backstop_tickets,
    ticket_body,
)


def _ctx(tracker):
    return Ctx("/x", "o/r", "origin/main", Path("/x"), tracker)


def _bug(n, body, **extra):
    return {
        "number": n,
        "state": "open",
        "body": body,
        "labels": [{"name": "bug"}],
        **extra,
    }


def test_open_tickets_are_the_bug_issues_with_a_marker_and_never_a_pull_request():
    t = tracker_memory.MemoryTracker(
        [
            _bug(1, '<!-- backstop suites: ["a"] -->'),
            _bug(2, "no marker"),
            _bug(3, '<!-- backstop suites: ["pr-only"] -->', pull_request={}),
            _bug(4, "<!-- backstop suites: not json -->"),
        ]
    )
    ctx = _ctx(t)
    assert open_backstop_tickets(ctx) == {"a": 1}


def test_a_tracker_that_cannot_list_is_a_backstop_error_not_an_empty_queue():
    ctx = _ctx(tracker_memory.MemoryTracker(broken={"issues": "gh down"}))
    with pytest.raises(BackstopError, match="gh down"):
        open_backstop_tickets(ctx)


def test_a_filed_ticket_carries_the_bug_and_ready_labels_and_its_url_comes_back():
    t = tracker_memory.MemoryTracker()
    ctx = _ctx(t)
    url = file_ticket(ctx, "abc", ["a/a_test.py"], "the body")
    assert url == "https://github.com/owner/repo/issues/1"
    assert [i["number"] for i in t.issues("ready-for-agent")] == [1]
    assert (
        t.issue(1)["body"].startswith("the body\n")
        and "a/a_test.py" in t.issue(1)["title"]
    )


def test_a_filed_red_seam_ticket_reads_as_unblocked_and_keeps_its_marker_before_the_section(
    monkeypatch,
):
    t = tracker_memory.MemoryTracker()
    ctx = _ctx(t)
    since = Since(["abc feature (#7)"], [], "")
    body = ticket_body(
        ctx,
        "tip",
        "last",
        ["a/a_test.py"],
        {"a/a_test.py": ("fails", "hit")},
        "log",
        since,
    )
    file_ticket(ctx, "tip", ["a/a_test.py"], body)
    filed = t.issue(1)["body"]
    assert filed.rstrip().endswith(
        "## Blocked by\n\n- None \u2014 can start immediately."
    ), filed
    assert filed.index("<!-- backstop suites:") < filed.index("## Blocked by"), filed
    assert open_backstop_tickets(ctx) == {"a/a_test.py": 1}
    monkeypatch.setenv("FRONTIER_SETTLE_SECONDS", "0")
    monkeypatch.syspath_prepend(str(HERE.parent / "implement-spec"))
    import frontier

    got = frontier.frontier("owner/repo", "ready-for-agent", tracker=t)
    assert [e["number"] for e in got["unblocked"]] == [1], got
    assert got["unresolved"] == [], got


def test_a_prs_listing_is_read_from_its_last_selector_comment_through_the_tracker():
    t = tracker_memory.MemoryTracker(
        pr_comments={
            7: [
                "selector: listed 1 suite from `c`\n\n```\nold\n```",
                "selector: listed 1 suite from `c`\n\n```\nnew\n```",
            ]
        }
    )
    ctx = _ctx(t)
    body, why = last_selector(ctx, "7")
    assert why is None and listing_of("7", body) == ({"new"}, None)
    body, why = last_selector(ctx, "8")
    assert body is None and "#8's comments could not be read" in why


def test_filing_a_red_night_files_once_then_reports_it_still_red(tmp_path):
    t = tracker_memory.MemoryTracker()
    ctx = Ctx("/x", "o/r", "origin/main", tmp_path, t)
    red = Night(RED, "a" * 40, ["a/a_test.py"], "log")
    first = file_red(ctx, red, None)
    assert first == (
        f"a/a_test.py failing at {'a' * 12}; filed "
        "https://github.com/owner/repo/issues/1; 0 selector misses on record"
    )
    again = file_red(ctx, red, None)
    assert again == f"still red: a/a_test.py at {'a' * 12}, open in #1"
    assert len(t.issues("bug")) == 1


def test_a_verdict_record_that_cannot_be_written_is_said_in_the_body(tmp_path, capsys):
    (tmp_path / "selector-verdicts-o__r.jsonl").mkdir()
    ctx = Ctx("/x", "o/r", "origin/main", tmp_path, tracker_memory.MemoryTracker())
    body = file_red(ctx, Night(RED, "a" * 40, ["a/a_test.py"], "log"), None)
    assert body.endswith("/issues/1; selector verdicts not recorded"), body
    assert "selector verdicts not recorded:" in capsys.readouterr().err


def test_a_filing_that_cannot_be_made_raises_the_whole_notification_body(tmp_path):
    broken = tracker_memory.MemoryTracker(broken={"issues": "gh down"})
    ctx = Ctx("/x", "o/r", "origin/main", tmp_path, broken)
    with pytest.raises(BackstopError) as failure:
        file_red(ctx, Night(RED, "a" * 40, ["a", "b"], "log"), None)
    said = str(failure.value)
    assert said.startswith(f"a, b failing at {'a' * 12}; no ticket filed: "), said
    assert "gh down" in said


@pytest.mark.parametrize(
    "suite, address",
    [
        ("node examples/z/z.test.mjs", "examples/z:z.test.mjs"),
        ("uv run python tests/a.py", "tests:a.py"),
        ("node top.test.mjs", "//:top.test.mjs"),
    ],
)
def test_a_suite_commands_pants_address_is_its_last_word_as_directory_and_file(
    suite, address
):
    assert address_of(suite) == address
