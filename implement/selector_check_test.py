"""`implement/selector_check.py`: `command` prints the repo's per-change
command, and at merge one `selector:` comment on the PR records the suites
the narrowed command selected, judging nothing.

Seam: the real script as a subprocess against a throwaway repo whose
`AGENTS.md` declares a `Narrowed` line, a fake `tests/all.sh` standing in for
the narrowed runner and a fake `gh` on PATH that records each comment.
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

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import fixture_identity

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import seam_declaration
import seam_gate
import seam_listing

SCRIPT = str(HERE / "selector_check.py")

FAKE_GH = """#!/bin/sh
[ -n "$GH_FAIL" ] && { echo "gh exploded" >&2; exit 1; }
printf '%s\\n' "$*" >> "$GH_LOG"
"""


def declared(narrowed=True):
    lines = [
        "## End-to-end seam",
        "",
        "- **Seam**: `bash tests/all.sh`",
        "- **Blind to**: the live editor",
    ]
    if narrowed:
        lines.append(
            "- **Narrowed**: `bash tests/all.sh --changed origin/main` over the changed suites"
        )
    return "\n".join(lines) + "\n"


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


def verdict(r):
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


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


def resolve(tmp_path, agents):
    root = tmp_path / "repo"
    root.mkdir()
    if agents is not None:
        (root / "AGENTS.md").write_text(agents)
    return subprocess.run(
        [sys.executable, SCRIPT, "command", "--root", str(root)],
        capture_output=True,
        text=True,
    )


SEAM_ONLY = "## End-to-end seam\n\n- **Seam**: `npm test` — every suite\n- **Blind to**: the live editor\n"


def test_command_prints_the_narrowed_command_when_one_is_declared(tmp_path):
    r = resolve(tmp_path, declared(narrowed=True))
    assert (r.returncode, r.stdout, r.stderr) == (
        0,
        "bash tests/all.sh --changed origin/main\n",
        "",
    )


def test_command_falls_back_to_the_seam_when_no_narrowed_line_is_declared(tmp_path):
    r = resolve(tmp_path, SEAM_ONLY)
    assert (r.returncode, r.stdout, r.stderr) == (0, "npm test\n", "")


@pytest.mark.parametrize(
    "agents, why",
    [
        (
            "## End-to-end seam\n\n- **Blind to**: everything\n",
            "declares neither a `Narrowed` nor a `Seam` line",
        ),
        ("# Notes\n\nno seam here\n", "has no `## End-to-end seam` section"),
        (None, "no AGENTS.md"),
        (
            "## End-to-end seam\n\n- **Seam**: `npm test`\n- **Narrowed**:\n",
            "the `Narrowed` line names no command",
        ),
        ("## End-to-end seam\n\n- **Seam**: **\n", "the `Seam` line names no command"),
    ],
)
def test_command_exits_non_zero_naming_the_gap_and_prints_no_command(
    tmp_path, agents, why
):
    r = resolve(tmp_path, agents)
    assert r.returncode == 1
    assert "Traceback" not in r.stderr, r.stderr
    assert r.stdout == ""
    assert why in r.stderr


def init_repo(tmp_path):
    """`(root, git)`: an empty repo under an isolated HOME and its git runner."""
    root = tmp_path / "repo"
    root.mkdir()
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "GIT_CONFIG_NOSYSTEM": "1",
        **fixture_identity.env(),
    }

    def git(*args):
        subprocess.run(
            ["git", *args], cwd=root, env=env, check=True, capture_output=True
        )

    git("init", "-q")
    return root, git


def based_repo(tmp_path):
    """A git repo whose base commit (`HEAD~1`) declares `echo base` as its
    `Narrowed` command and whose tip, the PR merged in, declares `echo pr`."""
    root, git = init_repo(tmp_path)
    for name in ("base", "pr"):
        (root / "AGENTS.md").write_text(
            f"## End-to-end seam\n\n- **Seam**: `true`\n- **Narrowed**: `echo {name}`\n"
        )
        git("add", ".")
        git("commit", "-qm", name)
    return root


def test_command_at_a_rev_reads_that_revs_section_not_the_working_tree(tmp_path):
    # A PR that edits its own seam section must not choose the command that gates it.
    root = based_repo(tmp_path)
    r = subprocess.run(
        [sys.executable, SCRIPT, "command", "--root", str(root), "--rev", "HEAD~1"],
        capture_output=True,
        text=True,
    )
    assert (r.returncode, r.stdout, r.stderr) == (0, "echo base\n", "")


def test_command_at_a_rev_with_no_agents_file_names_the_rev(tmp_path):
    root = based_repo(tmp_path)
    r = subprocess.run(
        [sys.executable, SCRIPT, "command", "--root", str(root), "--rev", "HEAD~2"],
        capture_output=True,
        text=True,
    )
    assert (r.returncode, r.stdout) == (1, "")
    assert "no AGENTS.md could be read at HEAD~2" in r.stderr


def test_list_and_comment_at_a_rev_record_the_command_the_rev_declares(tmp_path):
    root = based_repo(tmp_path)
    state = str(tmp_path / "state.json")
    listed = subprocess.run(
        [
            sys.executable,
            SCRIPT,
            "list",
            "--root",
            str(root),
            "--state",
            state,
            "--rev",
            "HEAD~1",
        ],
        capture_output=True,
        text=True,
    )
    assert listed.returncode == 0, listed.stderr
    r = subprocess.run(
        [
            sys.executable,
            SCRIPT,
            "comment",
            "--root",
            str(root),
            "--state",
            state,
            "--rev",
            "HEAD~1",
        ],
        capture_output=True,
        text=True,
    )
    assert verdict(r).startswith("selector: listed 1 suite from `echo base --list`"), (
        r.stdout
    )


def test_the_resolvers_refusal_prefix_is_the_one_drain_reads(tmp_path):
    sys.path.insert(0, str(HERE))
    from selector_check import UNDECLARED

    assert resolve(tmp_path, None).stderr.startswith(UNDECLARED)


def test_failing_suites_reads_whole_unindented_fail_lines_once_each(tmp_path):
    sys.path.insert(0, str(HERE))
    from seam_listing import failing_suites

    log = tmp_path / "seam.log"
    log.write_text(
        "PASS a/a.test.sh\n  FAIL b/b.test.sh\nFAIL node z/z.test.mjs\nFAIL c/c.test.sh\nFAIL node z/z.test.mjs\n"
    )
    assert failing_suites(str(log)) == (["node z/z.test.mjs", "c/c.test.sh"], None)
    log.write_text("npm ci failed\n")
    assert failing_suites(str(log)) == ([], "the seam's log has no `FAIL <suite>` line")
    assert failing_suites(str(tmp_path / "nope.log"))[1].startswith(
        "the seam's log could not be read"
    )


# -- the PR comment, over the issue module's in-memory adapter (#1786) ---------


def test_post_comments_through_the_tracker_and_says_why_it_could_not():
    sys.path.insert(0, str(HERE.parent / "common"))
    sys.path.insert(0, str(HERE))
    import tracker

    t = tracker.MemoryTracker()
    assert seam_listing.post(42, "me/repo", "selector: x", tracker=t) is None
    assert t.comments == [(42, "selector: x")]
    down = tracker.MemoryTracker(broken={"comment": "gh  down\nagain"})
    assert (
        seam_listing.post(42, "me/repo", "selector: x", tracker=down) == "gh down again"
    )


# --- #1895: the narrowed command diffs against the PR's base ---------------


def run_script(*args, home=None):
    env = (
        {**os.environ, "HOME": str(home), "GIT_CONFIG_NOSYSTEM": "1"} if home else None
    )
    return subprocess.run(
        [sys.executable, SCRIPT, *args], capture_output=True, text=True, env=env
    )


def test_command_base_replaces_the_changed_ref_so_a_slice_diffs_against_its_spec_branch(
    tmp_path,
):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "AGENTS.md").write_text(declared(narrowed=True))
    r = run_script("command", "--root", str(root), "--base", "origin/spec-7")
    assert (r.returncode, r.stdout, r.stderr) == (
        0,
        "bash tests/all.sh --changed origin/spec-7\n",
        "",
    )


def test_command_base_leaves_a_command_with_no_changed_flag_alone(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "AGENTS.md").write_text(SEAM_ONLY)
    r = run_script("command", "--root", str(root), "--base", "origin/spec-7")
    assert (r.returncode, r.stdout) == (0, "npm test\n")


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


# Helpers the seam modules' suites share.
SEAM_HEAD = "## End-to-end seam\n\n- **Seam**: `npm test`\n- **Blind to**: x\n"


def two_revs(tmp_path, before, after):
    root, git = init_repo(tmp_path)
    for text in (before, after):
        if text is not None:
            (root / "AGENTS.md").write_text(text)
        git("add", ".")
        git("commit", "-qm", "c", "--allow-empty")
    return root


def seam_section_run(root, a="HEAD~1", b="HEAD"):
    return run_script(
        "seam-section",
        "--root",
        str(root),
        "--base-rev",
        a,
        "--head-rev",
        b,
        home=root.parent,
    )


def assert_differs(root):
    r = seam_section_run(root)
    assert r.returncode == 1 and r.stdout == "differs\n", r.stderr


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


def test_a_listing_line_is_not_gate_text():
    plain = seam_gate.gate_text(seam_gate.seam_section(SEAM_HEAD))
    with_listing = (
        SEAM_HEAD + "- **Listing**: `node t.mjs --list`, which runs nothing\n"
    )
    assert seam_gate.gate_text(seam_gate.seam_section(with_listing)) == plain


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


# --- #2277: a repo that declares its CI runs the seam drops the slice's local run


CI_LINE = "- **CI**: runs the seam on PRs into spec-<p>\n"


def with_ci(line=CI_LINE):
    return declared() + line


def test_the_ci_line_reads_declared():
    assert seam_declaration.ci_in(with_ci()) == (True, None)


@pytest.mark.parametrize(
    "agents, why",
    [
        (declared(), "no `CI` line"),
        (with_ci("- **CI**: runs the seam on PRs\n"), "not the declaration"),
        (with_ci("- **CI**:\n"), "not the declaration"),
        (
            with_ci("- **CI**: runs the seam on PRs into spec-<p>, sometimes\n"),
            "not the declaration",
        ),
        ("# Notes\n", "no `## End-to-end seam` section"),
        (declared() + "```\n" + CI_LINE + "```\n", "no `CI` line"),
    ],
)
def test_no_ci_line_or_a_malformed_one_reads_not_declared_with_its_reason(agents, why):
    declared_, reason = seam_declaration.ci_in(agents)
    assert declared_ is False
    assert why in reason


def slice_command(tmp_path, agents):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "AGENTS.md").write_text(agents)
    return subprocess.run(
        [
            sys.executable,
            SCRIPT,
            "command",
            "--root",
            str(root),
            "--slice",
            "--base",
            "origin/spec-9",
        ],
        capture_output=True,
        text=True,
    )


def test_a_declared_repo_prints_no_local_suite_command_for_a_slice(tmp_path):
    r = slice_command(tmp_path, with_ci())
    assert (r.returncode, r.stdout) == (0, "")
    assert "CI is declared" in r.stderr


def test_an_undeclared_repo_prints_todays_command_for_a_slice(tmp_path):
    r = slice_command(tmp_path, declared())
    assert (r.returncode, r.stdout) == (
        0,
        "bash tests/all.sh --changed origin/spec-9\n",
    )


def test_a_malformed_ci_line_prints_todays_command_for_a_slice(tmp_path):
    r = slice_command(tmp_path, with_ci("- **CI**: runs the seam\n"))
    assert (r.returncode, r.stdout) == (
        0,
        "bash tests/all.sh --changed origin/spec-9\n",
    )


def test_adding_the_ci_line_reads_differs_for_the_seam_skip(tmp_path):
    root = two_revs(tmp_path, declared(), with_ci())
    assert_differs(root)


def test_a_declared_repo_still_prints_the_command_when_the_run_is_not_a_slices(
    tmp_path,
):
    r = resolve(tmp_path, with_ci())
    assert (r.returncode, r.stdout) == (0, "bash tests/all.sh --changed origin/main\n")


@pytest.mark.parametrize(
    "value",
    [
        "runs the seam on PRs into spec-<p>.",
        "Runs  the seam\ton PRs into spec-<p>",
        "RUNS THE SEAM ON PRS INTO SPEC-<P>",
    ],
)
def test_the_ci_declaration_ignores_case_whitespace_and_a_trailing_period(value):
    assert seam_declaration.ci_in(declared() + f"- **CI**: {value}\n") == (True, None)


def test_rewording_the_ci_line_reads_differs_whatever_its_words(tmp_path):
    root = two_revs(
        tmp_path, declared() + "- **CI**: nightly\n", declared() + "- **CI**: weekly\n"
    )
    assert_differs(root)
