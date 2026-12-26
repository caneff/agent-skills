import json
import subprocess

import pytest
import shellcmd
import tracker
import tracker_core

LOST = "gh issue view 5: error connecting to api.github.com"


class Gh:
    """A `shellcmd.gh` that fails to connect `lost` times, then answers `{}`; every call and the
    pauses between them are kept."""

    def __init__(self, monkeypatch, lost, error=LOST):
        self.lost, self.error, self.calls, self.naps = lost, error, [], []
        self.clock = 0.0
        monkeypatch.setattr(shellcmd, "gh", self)
        monkeypatch.setattr(tracker.time, "sleep", self.nap)
        monkeypatch.setattr(tracker.time, "monotonic", lambda: self.clock)

    def nap(self, seconds):
        self.naps.append(seconds)
        self.clock += seconds

    def __call__(self, args, ok=(0,), cwd=None, timeout=0):
        self.calls.append(args)
        if self.lost is None or len(self.calls) <= self.lost:
            raise shellcmd.CmdError(self.error)
        return subprocess.CompletedProcess(args, 0, stdout=json.dumps({"a": 1}))


def test_a_read_that_cannot_connect_is_asked_again_until_it_answers(monkeypatch):
    gh = Gh(monkeypatch, lost=3)
    view = tracker.GhTracker("o/r").issue_view(5, "comments")
    assert view == {"a": 1} and len(gh.calls) == 4


def test_a_read_that_never_connects_stops_with_the_error_named(monkeypatch):
    gh = Gh(monkeypatch, lost=None)
    with pytest.raises(tracker_core.TrackerError, match="error connecting"):
        tracker.GhTracker("o/r").issue_view(5, "comments")
    assert sum(gh.naps) < tracker_core.CONNECT_SECONDS and len(gh.calls) > 3


def test_a_write_is_never_asked_again(monkeypatch):
    gh = Gh(monkeypatch, lost=1)
    with pytest.raises(tracker_core.TrackerError, match="error connecting"):
        tracker.GhTracker("o/r").comment(5, "hi")
    assert len(gh.calls) == 1


def test_a_read_failing_for_another_reason_is_not_asked_again(monkeypatch):
    gh = Gh(monkeypatch, lost=1, error="gh issue view 5: HTTP 403 forbidden")
    with pytest.raises(tracker_core.TrackerError):
        tracker.GhTracker("o/r").issue_view(5, "comments")
    assert len(gh.calls) == 1


@pytest.mark.parametrize(
    "args,read",
    [
        (["api", "repos/o/r/issues/1"], True),
        (["api", "-X", "PATCH", "x", "-f", "body=1"], False),
        (["api", "x", "--method", "POST"], False),
        (["api", "x", "--method=POST"], False),
        (["api", "x", "-XPOST"], False),
        (["api", "x", "-fbody=1"], False),
        (["api", "x", "-F", "a=1"], False),
        (["api", "x", "--field", "a=1"], False),
        (["api", "x", "--field=a=1"], False),
        (["api", "x", "--raw-field", "a=1"], False),
        (["api", "x", "--input", "f.json"], False),
        (["api", "-X", "PATCH", "x"], False),
        (["api", "x", "-f", "a=1"], False),
        (["search", "prs"], True),
        (["issue", "view", "1"], True),
        (["pr", "list"], True),
        (["pr", "merge", "1"], False),
        (["issue", "comment", "1"], False),
        (["issue", "edit", "1"], False),
    ],
)
def test_only_a_read_is_repeated(args, read):
    assert tracker_core.is_read(args) is read


@pytest.mark.parametrize(
    "why",
    ["gh x: timed out after 120s", "TLS handshake timeout", "network is unreachable"],
)
def test_other_ways_a_connection_is_lost_are_asked_again(monkeypatch, why):
    gh = Gh(monkeypatch, lost=1, error=why)
    assert tracker.GhTracker("o/r").issue_view(5, "comments") == {"a": 1}
    assert len(gh.calls) == 2
