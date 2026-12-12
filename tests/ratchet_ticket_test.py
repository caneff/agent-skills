"""The standing ratchet ticket (#2430): `ratchet_ticket.py` against the
in-memory tracker, from a temp directory holding its own exception list."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "../common"))
import ratchet_ticket
from tracker import MemoryTracker


@pytest.fixture(autouse=True)
def listed(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / ratchet_ticket.LIST
    path.parent.mkdir()
    path.write_text("# why\nbig.py\n")
    return path


def open_ratchets(tracker):
    return [
        i for i in tracker.issues("ready-for-agent") if "<!-- ratchet -->" in i["body"]
    ]


def test_it_files_one_ready_for_agent_ticket(capsys):
    tracker = MemoryTracker()
    assert ratchet_ticket.run(tracker) == 0
    [ticket] = open_ratchets(tracker)
    assert "tests/file-size-exceptions.txt" in ticket["body"]
    assert "filed" in capsys.readouterr().out


def test_an_open_one_stops_a_second_filing(capsys):
    tracker = MemoryTracker()
    ratchet_ticket.run(tracker)
    ratchet_ticket.run(tracker)
    assert len(open_ratchets(tracker)) == 1
    assert "already open" in capsys.readouterr().out


def test_a_closed_one_is_refiled():
    tracker = MemoryTracker()
    ratchet_ticket.run(tracker)
    open_ratchets(tracker)[0]["state"] = "closed"
    ratchet_ticket.run(tracker)
    assert len(open_ratchets(tracker)) == 1


def test_an_empty_list_files_nothing(listed):
    listed.write_text("# why\n")
    tracker = MemoryTracker()
    assert ratchet_ticket.run(tracker) == 0
    assert open_ratchets(tracker) == []


@pytest.mark.parametrize("op", ["open_issues", "create_issue"])
def test_a_tracker_failure_is_reported_as_owed(op, capsys):
    tracker = MemoryTracker(broken={op: "gh is down"})
    assert ratchet_ticket.run(tracker) == 0
    assert capsys.readouterr().out.startswith(
        "owed: ratchet ticket not filed: gh is down"
    )


def test_a_truncated_issue_list_files_nothing(monkeypatch, capsys):
    monkeypatch.setattr(ratchet_ticket, "LIMIT", 1)
    tracker = MemoryTracker(
        issues=[{"number": 1, "state": "open", "body": "", "labels": []}]
    )
    ratchet_ticket.run(tracker)
    assert open_ratchets(tracker) == []
    assert "owed: ratchet ticket not filed" in capsys.readouterr().out


def test_a_missing_list_is_reported_as_owed(listed, capsys):
    listed.unlink()
    assert ratchet_ticket.run(MemoryTracker()) == 0
    assert capsys.readouterr().out.startswith("owed: ratchet ticket not filed")
