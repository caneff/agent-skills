"""`implement/seam_listing.py`: the listing step and the one `selector:` comment
it feeds, judging nothing.

Seam: `implement/selector_check.py` as a subprocess, and `seam_listing`'s own
functions in process where a test needs one directly, against a throwaway repo
whose `AGENTS.md` declares a `Narrowed` line, a fake `tests/all.sh` standing in
for the narrowed runner and a fake `gh` on PATH that records each comment.
Every `not checked` case asserts the reason it names, so a refusal for some
other cause does not pass for the one under test (`AGENTS.md` § Recurring
defect classes, class 3).
"""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import fixture_identity
import pytest
import seam_listing
from selector_check_testlib import (
    SCRIPT,
    declared,
    run_script,
    verdict,
)

FAKE_GH = """#!/bin/sh
[ -n "$GH_FAIL" ] && { echo "gh exploded" >&2; exit 1; }
printf '%s\\n' "$*" >> "$GH_LOG"
"""


class World:
    def __init__(
        self,
        tmp_path,
        narrowed=True,
        listing="alpha/a.test.sh\nbeta/b.test.sh\n",
        listing_exit=0,
    ):
        self.tmp = str(tmp_path)
        self.root = str(Path(self.tmp) / "repo")
        (Path(self.root) / "tests").mkdir(parents=True)
        with (Path(self.root) / "AGENTS.md").open("w") as f:
            f.write(declared(narrowed))
        # The runner's `--list` prints `LISTING` (a file) and exits `LISTING_EXIT`; the run itself is unused here.
        self.write(
            "tests/all.sh",
            '#!/bin/sh\ncase "$*" in *--list*) cat "$LISTING"; exit "${LISTING_EXIT:-0}";; esac\nexit 9\n',
        )
        (Path(self.root) / "tests" / "all.sh").chmod(0o755)
        self.listing_file = str(Path(self.tmp) / "listing.txt")
        with Path(self.listing_file).open("w") as f:
            f.write(listing)
        self.bin = str(Path(self.tmp) / "bin")
        Path(self.bin).mkdir()
        gh = str(Path(self.bin) / "gh")
        with Path(gh).open("w") as f:
            f.write(FAKE_GH)
        Path(gh).chmod(0o755)
        self.gh_log = str(Path(self.tmp) / "gh.log")
        self.state = str(Path(self.tmp) / "state.json")
        self.env = {
            **os.environ,
            "PATH": self.bin + os.pathsep + os.environ["PATH"],
            "GH_LOG": self.gh_log,
            "LISTING": self.listing_file,
            "LISTING_EXIT": str(listing_exit),
        }

    def write(self, rel, text):
        with (Path(self.root) / rel).open("w") as f:
            f.write(text)

    def script(self, *args, env=None):
        return subprocess.run(
            [sys.executable, SCRIPT, *args],
            capture_output=True,
            text=True,
            env={**self.env, **(env or {})},
            cwd=self.tmp,
        )

    def list(self, *extra, env=None):
        return self.script(
            "list", "--root", self.root, "--state", self.state, *extra, env=env
        )

    def comment(self, *extra, post=True, env=None):
        args = ["comment", "--root", self.root, "--state", self.state, *extra]
        if post:
            args += ["--pr", "42", "--repo", "me/repo"]
        return self.script(*args, env=env)

    def posted(self):
        if not Path(self.gh_log).exists():
            return []
        with Path(self.gh_log).open() as f:
            return f.read().splitlines()


def test_a_blank_state_path_is_not_a_state_file_to_remove(tmp_path, monkeypatch):
    # `Path("")` is `.`: an unset `--state` must not reach `unlink` on the
    # current directory, and the repo with no narrowed line still exits 3.
    monkeypatch.chdir(tmp_path)
    root = tmp_path / "repo"
    root.mkdir()
    (root / "AGENTS.md").write_text("# nothing declared\n")
    assert seam_listing.record_listing(str(root), "") is False


@pytest.fixture
def w(tmp_path):
    return World(tmp_path)


def test_the_comment_records_the_listing_and_judges_nothing(w):
    assert w.list().returncode == 0
    out = verdict(w.comment())
    assert out == (
        "selector: listed 2 suites from `bash tests/all.sh --changed origin/main --list`\n\n"
        "```\nalpha/a.test.sh\nbeta/b.test.sh\n```"
    )
    assert w.posted() == [
        "issue comment 42 --repo me/repo --body " + out.splitlines()[0],
        *out.splitlines()[1:],
    ]
    for word in ("clean", "miss", "hit"):
        assert f"selector: {word}" not in out


def test_one_suite_is_said_in_the_singular(tmp_path):
    w = World(tmp_path, listing="alpha/a.test.sh\n")
    w.list()
    assert verdict(w.comment(post=False)).startswith("selector: listed 1 suite from ")


@pytest.mark.parametrize(
    "listing, exit_code, why",
    [
        ("alpha/a.test.sh\n", 3, "exited 3"),
        ("", 0, "printed nothing"),
        ("   \n\n", 0, "printed nothing"),
    ],
)
def test_a_listing_that_failed_or_is_empty_is_not_checked_never_an_empty_selection(
    tmp_path, listing, exit_code, why
):
    w = World(tmp_path, listing=listing, listing_exit=exit_code)
    w.list()
    out = verdict(w.comment())
    assert out.startswith("selector: not checked: "), out
    assert why in out
    assert not any("selector: listed" in c for c in w.posted())


def test_a_listing_command_that_is_missing_is_not_checked(tmp_path):
    w = World(tmp_path)
    (Path(w.root) / "tests" / "all.sh").unlink()
    w.list()
    out = verdict(w.comment())
    assert out.startswith("selector: not checked: ")
    assert "exited 127" in out


def test_a_listing_step_that_never_ran_is_not_checked(w):
    # No `list` call: the state file is absent, which is not an empty selection.
    out = verdict(w.comment())
    assert out.startswith("selector: not checked: ")
    assert "no listing record" in out


def test_a_repo_with_no_narrowed_line_gets_no_listing_and_no_comment(tmp_path):
    w = World(tmp_path, narrowed=False)
    r = w.list()
    assert r.returncode == 3
    assert not Path(w.state).exists()
    r = w.comment()
    assert r.returncode == 0 and r.stdout == ""
    assert w.posted() == []


def test_a_narrowed_line_in_a_fence_is_an_example_not_a_declaration(tmp_path):
    w = World(tmp_path, narrowed=False)
    w.write(
        "AGENTS.md",
        "## End-to-end seam\n\n```\n- **Narrowed**: `bash tests/all.sh --changed origin/main`\n```\n",
    )
    assert w.list().returncode == 3


def test_a_narrowed_line_with_no_command_is_not_checked_not_silent(tmp_path):
    w = World(tmp_path, narrowed=False)
    w.write("AGENTS.md", "## End-to-end seam\n\n- **Narrowed**:\n")
    assert w.list().returncode == 0
    out = verdict(w.comment())
    assert out.startswith("selector: not checked: ")
    assert "names no command" in out


def test_a_failed_post_is_said_and_never_changes_the_script_status(w):
    """Evidence only: a gh outage exits 0, so no caller reads it as a reason
    to hold the merge."""
    w.list()
    r = w.comment(env={"GH_FAIL": "1"})
    assert r.returncode == 0
    assert "selector comment not posted: " in r.stdout
    assert r.stdout.rstrip().endswith(
        ": gh exploded"
    )  # gh's own reason, the end of the error line
    assert r.stdout.startswith("selector: listed 2 suites")


def test_suites_are_whole_lines_so_a_multi_word_command_is_one_suite(tmp_path):
    """The pilot runner labels a suite with its command line, so the listing
    is read one suite per line, never one per word."""
    w = World(
        tmp_path, listing="node examples/alpha/a.test.mjs\nuvx ruff check finders\n"
    )
    w.list()
    out = verdict(w.comment(post=False))
    assert out.splitlines()[0].startswith("selector: listed 2 suites ")
    assert out.splitlines()[3:5] == [
        "node examples/alpha/a.test.mjs",
        "uvx ruff check finders",
    ]


def test_a_state_file_that_is_not_json_is_unreadable_not_a_step_that_never_ran(w):
    with Path(w.state).open("w") as f:
        f.write("{not json")
    out = verdict(w.comment())
    assert out.startswith("selector: not checked: the listing record could not be read")
    assert "did not run" not in out


def test_list_removes_the_state_an_earlier_run_left_before_it_runs_anything(w):
    with Path(w.state).open("w") as f:
        json.dump(
            {"command": "x", "status": 0, "listing": ["zeta/z.test.sh"], "error": None},
            f,
        )
    w.list(
        env={"PATH": "/nonexistent"}
    )  # `sh` cannot start: the stale listing, which holds the suite, must be gone
    out = verdict(w.comment(post=False))
    assert out.startswith("selector: not checked: the listing command could not run")


def test_a_repo_with_no_line_leaves_no_state_even_when_an_earlier_run_wrote_one(
    tmp_path,
):
    w = World(tmp_path, narrowed=False)
    with Path(w.state).open("w") as f:
        f.write("{}")
    assert w.list().returncode == 3
    assert not Path(w.state).exists()


def test_failing_suites_reads_whole_unindented_fail_lines_once_each(tmp_path):
    log = tmp_path / "seam.log"
    log.write_text(
        "PASS a/a.test.sh\n  FAIL b/b.test.sh\nFAIL node z/z.test.mjs\nFAIL c/c.test.sh\nFAIL node z/z.test.mjs\n"
    )
    assert seam_listing.failing_suites(str(log)) == (
        ["node z/z.test.mjs", "c/c.test.sh"],
        None,
    )
    log.write_text("npm ci failed\n")
    assert seam_listing.failing_suites(str(log)) == (
        [],
        "the seam's log has no `FAIL <suite>` line",
    )
    assert seam_listing.failing_suites(str(tmp_path / "nope.log"))[1].startswith(
        "the seam's log could not be read"
    )


# -- the PR comment, over the issue module's in-memory adapter (#1786) ---------


def test_post_comments_through_the_tracker_and_says_why_it_could_not():
    import tracker_memory

    t = tracker_memory.MemoryTracker()
    assert seam_listing.post(42, "me/repo", "selector: x", tracker=t) is None
    assert t.comments == [(42, "selector: x")]
    down = tracker_memory.MemoryTracker(broken={"comment": "gh  down\nagain"})
    assert (
        seam_listing.post(42, "me/repo", "selector: x", tracker=down) == "gh down again"
    )


def test_list_base_runs_the_listing_against_the_base(tmp_path):
    root = tmp_path / "repo"
    (root / "tests").mkdir(parents=True)
    (root / "AGENTS.md").write_text(declared(narrowed=True))
    script = root / "tests" / "all.sh"
    script.write_text('#!/bin/sh\necho "args: $*"\n')
    script.chmod(0o755)
    state = tmp_path / "state.json"
    assert (
        run_script(
            "list",
            "--root",
            str(root),
            "--state",
            str(state),
            "--base",
            "origin/spec-7",
        ).returncode
        == 0
    )
    assert json.loads(state.read_text())["listing"] == [
        "args: --changed origin/spec-7 --list"
    ]


# --- #2240: the listing step runs only a command that lists ------------------

# `sh note.sh` leaves `ran.log` without any shell syntax of its own, so each
# case below is refused for the one splitting character it names.
CHAINED = "sh note.sh && bash tests/all.sh --changed origin/main"
NOTE = "echo ran >>ran.log\n"


def seam_with(narrowed, listing=None):
    text = declared(narrowed=False) + f"- **Narrowed**: `{narrowed}`\n"
    return text + (f"- **Listing**: `{listing}`\n" if listing else "")


@pytest.mark.parametrize(
    "narrowed, holds",
    [
        (CHAINED, "&"),
        ("sh note.sh; true", ";"),
        ("sh note.sh || true", "|"),
        ("sh note.sh & wait", "&"),
        ("echo $(sh note.sh)", "("),
        ("sh note.sh # the rest is a comment", "#"),
        ("sh note.sh >out", ">"),
        ("sh note.sh <note.sh", "<"),
        ("sh -c 'sh note.sh; true'", ";"),
    ],
)
def test_a_chain_with_no_listing_line_runs_nothing_and_is_not_checked(
    w, narrowed, holds
):
    w.write("note.sh", NOTE)
    w.write("AGENTS.md", seam_with(narrowed))
    assert w.list().returncode == 0
    assert not (Path(w.root) / "ran.log").exists()
    out = verdict(w.comment())
    assert out.startswith("selector: not checked: "), out
    assert f"is not one plain command (it holds `{holds}`)" in out
    assert "`Listing` line" in out


def test_a_chain_with_a_listing_line_runs_only_that_command(w):
    w.write("note.sh", NOTE)
    w.write(
        "AGENTS.md",
        seam_with(CHAINED, listing="bash tests/all.sh --changed origin/main --list"),
    )
    assert w.list("--base", "origin/spec-7").returncode == 0
    assert not (Path(w.root) / "ran.log").exists()
    assert verdict(w.comment(post=False)).startswith(
        "selector: listed 2 suites from "
        "`bash tests/all.sh --changed origin/spec-7 --list`\n"
    )


def test_a_listing_line_naming_no_command_runs_nothing(w):
    w.write("note.sh", NOTE)
    w.write("AGENTS.md", seam_with("sh note.sh") + "- **Listing**:\n")
    w.list()
    assert not (Path(w.root) / "ran.log").exists()
    assert "the `Listing` line names no command" in verdict(w.comment(post=False))


# A listing that leaves a grandchild behind a shell that waits on it.
HANGS = "sleep 60 & echo $! > pid; wait"


def gone(pid_file):
    pid = int(pid_file.read_text())
    for _ in range(50):
        try:
            state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
        except (FileNotFoundError, ProcessLookupError):  # reaped before or mid-read
            return True
        if state == "Z":
            return True
        time.sleep(0.1)
    os.kill(pid, signal.SIGKILL)
    return False


def test_a_listing_that_times_out_leaves_no_process_behind(w, monkeypatch):
    w.write("AGENTS.md", seam_with("true", listing=HANGS))
    monkeypatch.setattr(seam_listing, "LISTING_SECONDS", 2)
    assert seam_listing.record_listing(w.root, w.state) is True
    assert gone(Path(w.root) / "pid")
    assert "passed the 2s wall clock" in seam_listing.record(w.state)


def test_a_listing_dies_with_a_caller_whose_group_is_killed(w):
    # drain's wall clock and ctrl-C SIGKILL the group `list` runs in: the
    # listing's own group must not outlive it.
    w.write("AGENTS.md", seam_with("true", listing=HANGS))
    proc = subprocess.Popen(
        [sys.executable, SCRIPT, "list", "--root", w.root, "--state", w.state],
        env=w.env,
        start_new_session=True,
    )
    pid_file = Path(w.root) / "pid"
    for _ in range(100):
        if pid_file.exists() and pid_file.read_text().strip():
            break
        time.sleep(0.1)
    os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()
    assert gone(pid_file)


# The `cache:` section (#3078): the reused suites the gating run recorded in the
# repo's `seam-runs.jsonl`, under `$XDG_CACHE_HOME/<repo name>/`.


def git_at(w, *args):
    return subprocess.run(
        ["git", *args],
        cwd=w.root,
        env={**w.env, **fixture_identity.env()},
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def gated(w):
    """Make the world's tree a repo with a github origin and one commit, list it
    (as the merge does before the run), and return `(head, runs log path)`."""
    git_at(w, "init", "-q")
    git_at(w, "remote", "add", "origin", "https://github.com/me/repo.git")
    git_at(w, "add", ".")
    git_at(w, "commit", "-qm", "c")
    w.env.pop("SEAM_RUNS_LOG", None)
    w.env["XDG_CACHE_HOME"] = str(Path(w.tmp) / "cache")
    return git_at(w, "rev-parse", "HEAD"), Path(w.tmp, "cache/repo/seam-runs.jsonl")


def log_rows(log, *rows):
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a") as f:
        f.writelines(json.dumps(r) + "\n" for r in rows)


def cache_section(w, *rows_after_list, before=()):
    head, log = gated(w)
    if before:
        log_rows(log, *({"sha": head, **r} for r in before))
    assert w.script("list", "--root", w.root, "--state", w.state).returncode == 0
    if rows_after_list:
        log_rows(log, *({"sha": head, **r} for r in rows_after_list))
    r = w.script("comment", "--root", w.root, "--state", w.state)
    assert r.returncode == 0, r.stderr
    selector, sep, cache = r.stdout.rstrip("\n").partition("\n\ncache:")
    assert selector == SELECTOR_TWO, r.stdout
    return (sep + cache).lstrip("\n")


SELECTOR_TWO = (
    "selector: listed 2 suites from `bash tests/all.sh --changed origin/main --list`"
    "\n\n```\nalpha/a.test.sh\nbeta/b.test.sh\n```"
)


def test_the_suites_the_gating_run_reused_are_listed_under_cache(w):
    said = cache_section(w, {"reused": ["alpha:a.test.py", "beta:b.test.mjs"]})
    assert (
        said == "cache: reused 2 suites\n\n```\nalpha:a.test.py\nbeta:b.test.mjs\n```"
    )


def test_one_reused_suite_is_said_in_the_singular(w):
    said = cache_section(w, {"reused": ["alpha:a.test.py"]})
    assert said == "cache: reused 1 suite\n\n```\nalpha:a.test.py\n```"


def test_an_empty_reused_list_says_zero_suites(w):
    assert cache_section(w, {"reused": []}) == "cache: reused 0 suites"


def test_a_record_with_no_reused_field_adds_no_section(w):
    assert cache_section(w, {"passed": 1}) == ""


def test_a_repo_with_no_run_log_adds_no_section(w):
    assert cache_section(w) == ""


def test_only_the_records_the_gating_run_wrote_for_this_head_are_read(w):
    said = cache_section(
        w,
        {"reused": ["alpha:mine"]},
        {"sha": "0" * 40, "reused": ["other:head"]},
        before=({"reused": ["older:run"]},),
    )
    assert said == "cache: reused 1 suite\n\n```\nalpha:mine\n```"


def test_a_gating_run_that_wrote_no_record_is_not_checked_never_zero(w):
    said = cache_section(w, before=({"reused": []},))
    assert said.startswith("cache: not checked: no `seam-runs.jsonl` record for ")


def test_a_reused_field_that_is_not_a_list_of_addresses_is_not_checked(w):
    said = cache_section(w, {"reused": "alpha:a"})
    assert said == "cache: not checked: a record's `reused` is not a list of addresses"


def test_the_posted_comment_carries_both_sections(w):
    head, log = gated(w)
    w.script("list", "--root", w.root, "--state", w.state)
    log_rows(log, {"sha": head, "reused": ["alpha:a"]})
    w.script(
        "comment",
        "--root",
        w.root,
        "--state",
        w.state,
        "--pr",
        "7",
        "--repo",
        "me/repo",
    )
    posted = "\n".join(w.posted())
    assert "selector: listed 2 suites" in posted and "cache: reused 1 suite" in posted


def test_a_run_log_with_no_listing_state_is_not_checked(w):
    head, log = gated(w)
    log_rows(log, {"sha": head, "reused": []})
    out = verdict(w.comment(post=False))
    assert out.endswith(
        "cache: not checked: the run's record could not be looked for (FileNotFoundError)"
    )
