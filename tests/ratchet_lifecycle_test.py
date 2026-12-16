"""The file-size ratchet's two ways out, a sound split or a kept-whole entry,
driven end to end on one throwaway repo the way a worker meets them.

`check-file-size.py` is run as a command and `ratchet_ticket.run` against a
`MemoryTracker`, as their callers do. Blind to: whether a model follows the
recipes, `pr.md`'s per-piece lines or the Standards split lens (prose a test
does not assert, AGENTS.md § End-to-end seam).
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "../common"))
import ratchet_ticket
from file_size_fixtures import CAP, LIST, OLD, PAD, check, commit, git, make_repo, write
from tracker import MemoryTracker


@pytest.fixture
def repo(tmp_path):
    return make_repo(tmp_path)


REASON = (
    "one parser loop; the seam tried was tokenizer/parser, and 9 names would cross it"
)


def ratchet_titles(root, monkeypatch, capsys):
    monkeypatch.chdir(root)
    tracker = MemoryTracker()
    ratchet_ticket.run(tracker)
    return [
        i["title"] for i in tracker.issues("ready-for-agent")
    ], capsys.readouterr().out


def test_the_ratchet_runs_to_its_end_by_a_sound_split_and_a_kept_whole_entry(
    repo, monkeypatch, capsys
):
    # The base: an owed `big.py` behind a kept-whole `whole.py`, a vendored
    # skill's file over the cap, unlisted.
    (repo / "big.py").write_text(OLD + PAD)
    (repo / "caller.py").write_text("from big import moved\n")
    write(repo, "whole.py", CAP + 100)
    write(repo, "lockedskill/SKILL.md", CAP + 100)
    (repo / LIST).write_text(f"# why\nwhole.py # {REASON}\nbig.py\n")
    commit(repo)
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    code, out = check(repo)
    assert code == 0, out

    # The one-file ticket names the first owed entry, never the kept-whole one.
    titles, _ = ratchet_titles(repo, monkeypatch, capsys)
    assert titles == ["Ratchet: big.py"]

    # A recipe names the keep-whole way out.
    code, out = check(repo, "--recipe", "big.py")
    assert "whole" in out

    # The worker's change: the kept-whole file and the vendored file grow, a
    # new over-cap file is kept whole in the same change, and `big.py` is
    # split with its caller left on the old path.
    write(repo, "whole.py", CAP + 900)
    write(repo, "lockedskill/SKILL.md", CAP + 900)
    write(repo, "notes/fresh.md", CAP + 100)
    (repo / "big.py").write_text(
        "def _hidden():\n    return 2\n\n\ndef kept():\n    return 3\n"
    )
    (repo / "piece.py").write_text("def moved():\n    return 1\n")
    (repo / LIST).write_text(f"# why\nwhole.py # {REASON}\nnotes/fresh.md # {REASON}\n")
    commit(repo)
    code, out = check(repo)
    assert code == 1
    assert (
        "caller.py: still imports moved from big.py, which now lives in piece.py" in out
    )
    for excused in ("whole.py:", "notes/fresh.md:", "lockedskill/"):
        assert not any(ln.startswith(excused) for ln in out.splitlines()), out

    # Repointing the caller makes the split sound, and the gate says it judged it.
    (repo / "caller.py").write_text("from piece import moved\n")
    commit(repo)
    code, out = check(repo)
    assert code == 0, out
    assert "judged the split of big.py into piece.py: 0 refusal(s)" in out

    # Only kept-whole entries remain: the loop ends and files nothing.
    titles, said = ratchet_titles(repo, monkeypatch, capsys)
    assert titles == []
    assert "only kept-whole entries, no ticket owed" in said


def test_a_crossing_change_lists_the_file_and_the_ratchet_files_for_it_once(
    repo, monkeypatch, capsys
):
    write(repo, "small.py", CAP + 1)
    (repo / LIST).write_text(f"# why\nbig.py # {REASON}\nsmall.py\n")
    commit(repo)
    code, out = check(repo)
    assert code == 0, out
    monkeypatch.chdir(repo)
    tracker = MemoryTracker()
    ratchet_ticket.run(tracker)
    ratchet_ticket.run(tracker)
    titles = [i["title"] for i in tracker.issues("ready-for-agent")]
    assert titles == ["Ratchet: small.py"]
    assert "already open" in capsys.readouterr().out
