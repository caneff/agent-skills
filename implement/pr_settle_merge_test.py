import owners
import pr_door
import pr_settle
import pytest
import tracker_memory
from pr_settle_testlib import BASE, SHA, Clock, run_check, view


def merge_with(outcomes, views=None, ci=lambda: False, merged=None, hold=lambda: None):
    """`merge` where the n-th `gh pr merge` returns `outcomes[n]` as (code, text).
    `merged` is `{base: [{number, body}]}`, the PRs the spec integration branches took."""
    clock, calls = Clock(), []
    seq = list(views or [view("CLEAN")])
    reads = []

    def read():
        reads.append(1)
        return seq[min(len(reads), len(seq)) - 1]

    def gh_merge(head):
        calls.append(head)
        return outcomes[min(len(calls), len(outcomes)) - 1]

    try:
        pr_settle.merge(
            read,
            gh_merge,
            SHA,
            sleep=clock.sleep,
            now=clock.now,
            poll=5,
            ci=ci,
            advisory=lambda base: set(),
            comment=lambda body: None,
            hold=hold,
            merged_prs=lambda base: (merged or {}).get(base, []),
        )
    except pr_settle.SettleError as exc:
        return exc, calls, reads
    return None, calls, reads


def test_a_held_merge_is_not_merged_and_says_why():
    exc, calls, _ = merge_with([(0, "")], hold=lambda: "waits on drain (pid 1)")
    assert isinstance(exc, pr_settle.BusyError) and not calls
    assert "waits on drain (pid 1)" in str(exc)


def test_the_hold_is_asked_again_before_each_merge_attempt():
    answers = iter([None, "a run started"])
    exc, calls, _ = merge_with([BASE, (0, "")], hold=lambda: next(answers))
    assert isinstance(exc, pr_settle.BusyError) and calls == [SHA]


def test_merge_waits_for_a_check_to_register_in_a_pull_request_repo():
    exc, calls, reads = merge_with(
        [(0, "")],
        views=[view("CLEAN"), view("CLEAN", checks=[run_check()])],
        ci=lambda: True,
    )
    assert exc is None and calls == [SHA] and len(reads) == 2


def test_merge_refuses_when_no_check_ever_registers_in_a_pull_request_repo():
    exc, calls, _ = merge_with([(0, "")], views=[view("CLEAN")], ci=lambda: True)
    assert (
        isinstance(exc, pr_settle.SettleError)
        and "no check registered" in str(exc)
        and not calls
    )


def test_merge_succeeds_first_time():
    exc, calls, _ = merge_with([(0, "")])
    assert exc is None and calls == [SHA]


def test_merge_retries_a_base_branch_modified_refusal_then_succeeds():
    exc, calls, reads = merge_with([BASE, BASE, (0, "")])
    assert exc is None and len(calls) == 3
    assert len(reads) >= 3  # settled again before each retry


def test_merge_gives_up_after_three_retries():
    exc, calls, _ = merge_with([BASE])
    assert isinstance(exc, pr_settle.SettleError)
    assert len(calls) == 4
    assert "Base branch was modified" in str(exc)


def test_merge_does_not_retry_another_refusal():
    exc, calls, _ = merge_with([(1, "GraphQL: Pull request is not mergeable")])
    assert isinstance(exc, pr_settle.SettleError) and len(calls) == 1
    assert "not mergeable" in str(exc)


def test_merge_binds_to_the_head_it_was_given():
    exc, calls, _ = merge_with([(0, "")], views=[view("CLEAN", head="b" * 40)])
    assert isinstance(exc, pr_settle.SettleError) and calls == []
    assert "moved" in str(exc)


def test_the_reader_reads_the_view_through_the_tracker_with_the_extra_fields():
    t = tracker_memory.MemoryTracker(pr_views={7: view("CLEAN")})
    assert pr_settle.gh_reader(7, "o/r", "number", tracker=t)() == view("CLEAN")


def test_a_reader_whose_tracker_cannot_answer_is_a_settle_error_not_a_view():
    t = tracker_memory.MemoryTracker(broken={"pr_view": "gh down"})
    with pytest.raises(pr_settle.SettleError, match="gh pr view failed: gh down"):
        pr_settle.gh_reader(7, "o/r", tracker=t)()


def test_the_merger_squashes_at_the_head_and_reports_zero():
    t = tracker_memory.MemoryTracker()
    assert pr_settle.gh_merger(7, "o/r", tracker=t)(SHA) == (0, "")
    assert t.merges == [(7, SHA)]


def test_the_merger_hands_back_the_refusal_text_the_retry_reads():
    t = tracker_memory.MemoryTracker(broken={"merge": BASE[1]})
    code, text = pr_settle.gh_merger(7, "o/r", tracker=t)(SHA)
    assert code == 1 and pr_settle.BASE_MODIFIED in text


def test_the_ownership_check_passes_the_owner_and_refuses_anyone_else():
    pr_settle.require_own_repo(
        "Me/r", tracker=tracker_memory.MemoryTracker(viewer="me")
    )
    with pytest.raises(pr_settle.SettleError, match="not the gh login"):
        pr_settle.require_own_repo(
            "o/r", tracker=tracker_memory.MemoryTracker(viewer="me")
        )


def test_the_ownership_check_passes_an_owner_on_the_owned_list_and_no_other_org():
    pr_settle.require_own_repo(
        "ChinStrap45/r", tracker=tracker_memory.MemoryTracker(viewer="caneff")
    )
    with pytest.raises(pr_settle.SettleError, match="nor on the owned-owners list"):
        pr_settle.require_own_repo(
            "chinstrap46/r", tracker=tracker_memory.MemoryTracker(viewer="caneff")
        )


def test_the_ownership_check_refuses_when_the_owned_list_cannot_be_read(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(owners, "OWNERS_FILE", str(tmp_path / "missing"))
    with pytest.raises(
        pr_settle.SettleError, match=r"owned-owners list .* cannot be read"
    ):
        pr_settle.require_own_repo(
            "chinstrap45/r", tracker=tracker_memory.MemoryTracker(viewer="caneff")
        )


def test_the_ownership_check_refuses_when_the_login_cannot_be_read():
    with pytest.raises(pr_settle.SettleError, match="could not read the gh login"):
        pr_settle.require_own_repo(
            "o/r",
            tracker=tracker_memory.MemoryTracker(broken={"viewer_login": "no auth"}),
        )


@pytest.mark.parametrize(
    "body",
    [
        "Door: two-way: nothing",
        "Door: two-way: writes ~/.cache\r\nSize: medium\r\n",
        "Door: two-way",
    ],
)
def test_a_two_way_door_line_merges(body):
    exc, calls, _ = merge_with([(0, "")], views=[view(body=body)])
    assert exc is None and calls == [SHA]


@pytest.mark.parametrize(
    "body",
    [
        None,
        "",
        "Closes #1\n\nSize: small",
        "Door: one-way: a version published",
        "Door: two-way: nothing\nDoor: one-way: money spent",
        "Door: two-way or one-way",
        "Door: two-wayish",
        "```\nDoor: two-way: nothing\n```",
        "    Door: two-way: nothing",
        "> Door: two-way: nothing",
        "<!--\nDoor: two-way: nothing\n-->",
        "- Door: two-way: nothing",
    ],
)
def test_anything_but_a_two_way_door_line_is_one_way_and_is_not_merged(body):
    exc, calls, _ = merge_with([(0, "")], views=[view(body=body)])
    assert isinstance(exc, pr_settle.OneWayError), exc
    assert str(exc).startswith(pr_door.ONE_WAY) and calls == []


def test_a_one_way_refusal_names_the_cause_the_body_gives():
    exc, _, _ = merge_with(
        [(0, "")], views=[view(body="Door: one-way: a message sent")]
    )
    assert "a message sent" in str(exc)


ONE_WAY_BODY = "Closes #1\n\nDoor: one-way: a version published\n"


def spec_view(base="main", head="implement-5", body=ONE_WAY_BODY):
    return view(body=body, base=base, branch=head)


def test_a_one_way_slice_pr_into_a_spec_branch_merges():
    exc, calls, _ = merge_with([(0, "")], views=[spec_view(base="spec-7")])
    assert exc is None and calls == [SHA]


def test_a_body_with_no_door_line_into_a_spec_branch_merges():
    exc, calls, _ = merge_with(
        [(0, "")], views=[spec_view(base="spec-7", body="Closes #1")]
    )
    assert exc is None and calls == [SHA]


def test_a_branch_that_only_looks_like_a_spec_branch_is_still_held():
    for base in ("spec-x", "spec-7-old", "myspec-7"):
        exc, calls, _ = merge_with([(0, "")], views=[spec_view(base=base)])
        assert isinstance(exc, pr_settle.OneWayError), base
        assert calls == []


SLICES = {
    "spec-7": [
        {"number": 11, "body": "Door: two-way: nothing"},
        {"number": 12, "body": ONE_WAY_BODY},
        {"number": 13, "body": "Closes #3"},
        {"number": 14, "body": "Door: two-wayish"},
        {"number": 15, "body": "Door: two-way: nothing\nDoor: one-way: money spent"},
    ]
}


def merge_integration(merged, body="Door: two-way: nothing"):
    return merge_with(
        [(0, "")], views=[spec_view(head="spec-7", body=body)], merged=merged
    )


def test_a_two_way_integration_pr_is_refused_naming_the_one_way_slices():
    exc, calls, _ = merge_integration(SLICES)
    assert isinstance(exc, pr_settle.OneWayError), exc
    assert str(exc).startswith(pr_door.ONE_WAY) and calls == []
    assert "slice PR #12, #14, #15 merged" in str(exc)


def test_a_slice_with_no_door_line_does_not_hold_the_integration_pr():
    silent = {
        "spec-7": [
            {"number": 11, "body": "Closes #3"},
            {"number": 12, "body": None},
            {"number": 13, "body": "<!--\nDoor: one-way: money spent\n-->"},
        ]
    }
    exc, calls, _ = merge_integration(silent)
    assert exc is None and calls == [SHA]


def test_an_integration_pr_with_no_door_line_of_its_own_is_held():
    exc, calls, _ = merge_integration({}, body="Closes #3")
    assert isinstance(exc, pr_settle.OneWayError) and calls == []
    assert "no `Door:` line" in str(exc)


def test_a_two_way_integration_pr_over_two_way_slices_merges():
    two = {"spec-7": [{"number": 11, "body": "Door: two-way: nothing"}]}
    exc, calls, _ = merge_integration(two)
    assert exc is None and calls == [SHA]


def test_a_one_way_integration_pr_is_held_on_its_own_line():
    exc, calls, _ = merge_integration(SLICES, body=ONE_WAY_BODY)
    assert isinstance(exc, pr_settle.OneWayError) and calls == []
    assert "a version published" in str(exc) and "#12" not in str(exc)


class LosesItsAnswer:
    """A tracker whose first merge call raises a lost connection; that merge lands when `lands`.
    The PR reads MERGED once any merge has landed, else `state`."""

    def __init__(self, lands, state="OPEN", refusal=None):
        self.lands, self.state, self.refusal, self.merges = lands, state, refusal, []

    def merge(self, pr, head):
        self.merges.append((pr, head))
        if self.refusal:
            raise pr_settle.tracker_core.TrackerError(self.refusal)
        if self.lands or self.merges[1:]:
            self.state = "MERGED"
        if not self.merges[1:]:
            raise pr_settle.tracker_core.TrackerError(
                "gh pr merge: error connecting to api.github.com"
            )

    def pr_view(self, pr, fields):
        return {"state": self.state}


def test_a_merge_that_lost_its_answer_after_landing_is_not_merged_twice(monkeypatch):
    monkeypatch.setattr(pr_settle.time, "sleep", lambda s: None)
    t = LosesItsAnswer(lands=True)
    assert pr_settle.gh_merger(7, "o/r", tracker=t)(SHA) == (0, "")
    assert t.merges == [(7, SHA)]


def test_a_merge_that_never_reached_github_is_tried_again_once_the_read_says_so(
    monkeypatch,
):
    monkeypatch.setattr(pr_settle.time, "sleep", lambda s: None)
    t = LosesItsAnswer(lands=False)
    assert pr_settle.gh_merger(7, "o/r", tracker=t)(SHA) == (0, "")
    assert t.merges == [(7, SHA), (7, SHA)]


def test_a_refused_merge_is_not_read_about_or_tried_again():
    t = LosesItsAnswer(lands=False, refusal="Head branch was modified")
    code, text = pr_settle.gh_merger(7, "o/r", tracker=t)(SHA)
    assert code == 1 and "Head branch" in text and t.merges == [(7, SHA)]


def test_a_lost_answer_followed_by_an_unreadable_state_is_not_merged_again():
    t = LosesItsAnswer(lands=False, state=None)
    code, text = pr_settle.gh_merger(7, "o/r", tracker=t)(SHA)
    assert code == 1 and "not OPEN or MERGED" in text and t.merges == [(7, SHA)]
