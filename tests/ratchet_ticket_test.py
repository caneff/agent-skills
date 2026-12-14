"""The standing ratchet ticket (#2430): `ratchet_ticket.py` against the
in-memory tracker, from a temp directory holding its own exception list."""

import fcntl
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "../common"))
import ratchet_ticket
from tracked_scan import GIT_ENV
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
    out = capsys.readouterr().out
    assert "owed: ratchet ticket not filed" in out
    assert "may be incomplete" in out


def test_the_list_stays_locked_while_the_tracker_is_asked(listed):
    class Probe(MemoryTracker):
        def create_issue(self, *args, **kwargs):
            with listed.open() as other, pytest.raises(BlockingIOError):
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return super().create_issue(*args, **kwargs)

    tracker = Probe()
    ratchet_ticket.run(tracker)
    assert len(open_ratchets(tracker)) == 1


@pytest.mark.parametrize(
    ("origin", "why"),
    [
        ("https://example.invalid/x/y.git", "not a github.com remote"),
        (None, "origin"),
    ],
)
def test_the_script_owes_the_ticket_when_origin_names_no_repo(tmp_path, origin, why):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, env=GIT_ENV, check=True)
    if origin:
        subprocess.run(
            ["git", "remote", "add", "origin", origin],
            cwd=tmp_path,
            env=GIT_ENV,
            check=True,
        )
    run = subprocess.run(
        [sys.executable, ratchet_ticket.__file__],
        cwd=tmp_path,
        env={**GIT_ENV, "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
    )
    assert run.returncode == 0, run.stderr
    assert run.stdout.startswith("owed: ratchet ticket not filed: ")
    assert why in run.stdout


def test_a_missing_list_is_reported_as_owed(listed, capsys):
    listed.unlink()
    assert ratchet_ticket.run(MemoryTracker()) == 0
    assert capsys.readouterr().out.startswith("owed: ratchet ticket not filed")


def test_only_kept_whole_entries_file_nothing_and_say_so(listed, capsys):
    listed.write_text("# why\nbig.py # one reader top to bottom\n")
    tracker = MemoryTracker()
    assert ratchet_ticket.run(tracker) == 0
    assert open_ratchets(tracker) == []
    assert "only kept-whole entries, no ticket owed" in capsys.readouterr().out


def test_an_owed_entry_beside_a_kept_whole_one_still_files(listed):
    listed.write_text("a.py # reason\nb.py\n")
    tracker = MemoryTracker()
    ratchet_ticket.run(tracker)
    assert len(open_ratchets(tracker)) == 1


def test_an_empty_reason_is_not_kept_whole(listed):
    listed.write_text("a.py #\n")
    assert ratchet_ticket.entries(listed.read_text()) == {"a.py": ""}
    tracker = MemoryTracker()
    ratchet_ticket.run(tracker)
    assert len(open_ratchets(tracker)) == 1


def test_the_ticket_names_the_first_owed_path_in_title_and_body():
    listed_path = Path(ratchet_ticket.LIST)
    listed_path.write_text("k.py # reason\nfirst.py\nsecond.py\n")
    tracker = MemoryTracker()
    ratchet_ticket.run(tracker)
    [ticket] = open_ratchets(tracker)
    assert "first.py" in ticket["title"]
    assert "second.py" not in ticket["title"] + ticket["body"]
    assert "k.py" not in ticket["title"] + ticket["body"]
    assert "check-file-size.py --recipe first.py" in ticket["body"]


def test_the_body_states_both_ways_out_and_drops_the_old_rules():
    tracker = MemoryTracker()
    ratchet_ticket.run(tracker)
    [ticket] = open_ratchets(tracker)
    body = " ".join(ticket["body"].split())
    assert "kept whole" in body.lower()
    assert "seam that was tried" in body
    assert "one entry point" in body
    assert "change nothing else" not in body
    assert "smallest listed file" not in body
