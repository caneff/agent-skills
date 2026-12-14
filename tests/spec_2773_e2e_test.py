"""Spec #2773's closing check: the file-size ratchet's two ways out, driven
end to end on one throwaway repo the way a worker meets them.

`check-file-size.py` is run as a command and `ratchet_ticket.run` against a
`MemoryTracker`, as their callers do. Blind to: whether a model follows the
recipes, `pr.md`'s per-piece lines or the Standards split lens (prose a test
does not assert, AGENTS.md § End-to-end seam), and the first ratchet ticket
filed on the real tracker once the spec closes (an open of the real thing).
"""

# ruff: noqa: F811
import sys
from pathlib import Path

from check_file_size_test import CAP, CHECK, LIST, check, commit, git, repo, write  # noqa: F401  (a fixture)
from check_split_test import OLD, PAD

sys.path.insert(0, str(Path(__file__).resolve().parent / "../common"))
import ratchet_ticket
from tracker import MemoryTracker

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
    write(repo, "sub/fresh.py", CAP + 100)
    (repo / "big.py").write_text(
        "def _hidden():\n    return 2\n\n\ndef kept():\n    return 3\n"
    )
    (repo / "piece.py").write_text("def moved():\n    return 1\n")
    (repo / LIST).write_text(f"# why\nwhole.py # {REASON}\nsub/fresh.py # {REASON}\n")
    commit(repo)
    code, out = check(repo)
    assert code == 1
    assert (
        "caller.py: still imports moved from big.py, which now lives in piece.py" in out
    )
    for excused in ("whole.py:", "sub/fresh.py:", "lockedskill/"):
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


def test_an_owed_entry_does_not_excuse_a_new_over_cap_file(repo):
    write(repo, "fresh.py", CAP + 100)
    (repo / LIST).write_text("# why\nbig.py\nfresh.py\n")
    commit(repo)
    code, out = check(repo)
    assert code == 1
    assert "fresh.py" in out
