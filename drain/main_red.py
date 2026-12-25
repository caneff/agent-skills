"""A red seam run compared with the same command on main (#2622): which of its failures were
already red there, and which only the PR's tree shows. The contract: `drain/CONTRACT.md`.

By hand, from the primary checkout, after the merge-step run went red (`merge-seam.md`):
`main_red.py --root . --main origin/<default> --head <sha> --command "<cmd>" --log <red run's
output>`, which prints the same split.
"""

import argparse
import re
import sys
import tempfile
from pathlib import Path

for _dir in ("drain", "implement-spec", "implement", "common"):
    sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / _dir))

import drain_config
import scratch_run
import shellcmd
from scratch_run import one_line

# `FAIL <name>` / `PASS <name>`: what `tests/all.sh`, a `node --test` reporter and a scenario
# report print. The name ends before a ` — <detail>` and before a trailing `(<time> ...)`.
# An indented line is a name only inside a failing suite's block (`results`): `tests/all.sh`
# indents what it reprints under `FAIL <label>`, while a passing test may print `  FAIL ...` as
# sample output anywhere (#3300).
_RESULT = re.compile(r"^( {0,2})(FAIL|PASS):?[ \t]+(.+?)[ \t]*$")
_TIMING = re.compile(r"\s*\([^()]*\d(?:\.\d+)?m?s\b[^()]*\)$")
NAMES_SHOWN = 8
# the shell's "cannot execute" and "not found": the command did not run
_UNRUNNABLE = (126, 127)
# main's runs already made by this process, so a second try does not pay for one again
_RUNS = {}


def results(text):
    """`(failed, passed)` names in a run's output, in first-seen order."""
    found = {"FAIL": {}, "PASS": {}}
    in_failing_suite = False
    for line in text.splitlines():
        match = _RESULT.match(line)
        if not match:
            # a line at the left edge ends the block; an indented one stays inside it
            in_failing_suite = in_failing_suite and line.startswith(" ")
            continue
        indent, kind, rest = match.groups()
        if not indent:
            in_failing_suite = kind == "FAIL"
        elif not in_failing_suite:
            continue
        name = _TIMING.sub("", rest.split(" — ")[0]).strip()
        if name:
            found[kind][name] = None
    return list(found["FAIL"]), list(found["PASS"])


def changed_paths(root, main, head):
    out = shellcmd.git(
        ["diff", "--name-only", "--no-renames", "-z", f"{main}...{head}"], cwd=root
    ).stdout
    return tuple(filter(None, out.split("\0")))


def marked_main(root, main, paths):
    """The sha of main plus one commit that marks `paths` as changed, so a command
    narrowed by the diff selects there what it selected on the PR. A check that reads
    file modes or trailing blank lines can go red from the mark itself."""
    scratch = tempfile.mkdtemp(prefix="main-red-")
    with shellcmd.scratch_worktree(root, main, scratch):
        for path in paths:
            file = Path(scratch, path)
            if file.is_symlink() or not file.is_file():
                continue
            if file.stat().st_mode & 0o111:
                with file.open("ab") as f:
                    f.write(b"\n")
                shellcmd.git(["add", "-f", "--", path], cwd=scratch)
            else:
                shellcmd.git(["update-index", "--chmod=+x", "--", path], cwd=scratch)
        shellcmd.git(
            [
                "commit",
                "-q",
                "--no-verify",
                "--allow-empty",
                "-m",
                "main, PR paths marked",
            ],
            cwd=scratch,
        )
        return shellcmd.git(["rev-parse", "HEAD"], cwd=scratch).stdout.strip()


def names(items):
    shown = ", ".join(items[:NAMES_SHOWN])
    more = len(items) - NAMES_SHOWN
    return f"{shown} (+{more} more)" if more > 0 else shown


def _unchecked(why):
    """`split`'s answer for a main run that says nothing about main."""
    return f"main not checked: {why}", [], [], False


def split(failed, main_code, main_text, main):
    """`(line, on_main, only_pr, main_failed)`: what a red run whose output named `failed` owes
    to main, whose run of the same command exited `main_code` printing `main_text`. A run that
    could not run, or said nothing, answers nothing: `main not checked:` and `main_failed`
    false."""
    sha = main[:12]
    if main_code == drain_config.DEFER_EXIT:
        return _unchecked(f"its run at {sha} exited {main_code} (not now)")
    if main_code in _UNRUNNABLE:  # a script only the PR adds is not there to run
        return _unchecked(f"its command could not run at {sha} (exit {main_code})")
    main_failed, main_passed = results(main_text)
    # an exit status alone cannot tell a red main from a command that never got going
    # (`python3` on a script only the PR adds exits 2), so it is no answer (#2653)
    if main_code and not (main_failed or main_passed):
        return _unchecked(
            f"its run at {sha} exited {main_code} and printed no `FAIL` or `PASS` "
            "line, so main may be red"
        )
    if not main_code:
        if not failed:
            return f"the same command passes on main {sha}", [], [], False
        line = f"red only on the PR: {names(failed)} (main's run at {sha} passed)"
        return line, [], failed, False
    if not failed:
        return (
            f"the command also fails on main {sha}; the PR's run prints no `FAIL <name>` "
            "line to compare",
            [],
            [],
            True,
        )
    on_main = [n for n in failed if n in main_failed]
    only_pr = [n for n in failed if n not in main_failed and n in main_passed]
    unknown = [n for n in failed if n not in main_failed and n not in main_passed]
    parts = [
        f"{label}: {names(found)}"
        for label, found in (
            (f"already red on main {sha}", on_main),
            ("red only on the PR", only_pr),
            ("main's run did not report", unknown),
        )
        if found
    ]
    return "; ".join(parts), on_main, only_pr, True


def run_main(root, main, paths, command, log, timeout, env):
    """`(exit code, output)` of `command` on the marked main, made once per process for the
    same sha, paths and command. A run that could not be made raises, and is not kept."""
    key = (root, main, paths, command, env)
    if key not in _RUNS:
        code = 0
        try:
            scratch_run.run_in_scratch_tree(
                root, marked_main(root, main, paths), env + command, log, timeout
            )
        except scratch_run.ScratchError as exc:
            if exc.code is None:
                raise
            code = exc.code
        text = Path(log).read_text(errors="replace")
        if code == drain_config.DEFER_EXIT:
            return code, text  # "not now" is no answer to keep
        _RUNS[key] = code, text
    return _RUNS[key]


def compare(root, main, head, command, pr_text, log, timeout, env=""):
    """`(line, on_main, only_pr, main_failed)` for a red run of `command` on `head` merged into
    `main` whose output was `pr_text`. main's run writes to `log`; `env` is shell run before the
    command. A main run that cannot be made is said, never read as main passing."""
    failed, _ = results(pr_text)
    try:
        code, text = run_main(
            root,
            main,
            changed_paths(root, main, head),
            command,
            log,
            timeout,
            env,
        )
    except (scratch_run.ScratchError, shellcmd.CmdError, OSError) as exc:
        return _unchecked(one_line(exc, 150))
    return split(failed, code, text, main)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    for flag in ("--root", "--main", "--head", "--command", "--log"):
        parser.add_argument(flag, required=True)
    args = parser.parse_args(argv)
    sha = shellcmd.git(["rev-parse", args.main], cwd=args.root).stdout.strip()
    with tempfile.NamedTemporaryFile(
        prefix="main-red-", suffix=".log", delete=False
    ) as f:
        main_log = f.name
    line, *_ = compare(
        args.root,
        sha,
        args.head,
        args.command,
        Path(args.log).read_text(errors="replace"),
        main_log,
        drain_config.WALL_CLOCK_SECONDS,
    )
    print(line)
    print(f"main's run: {main_log}")


if __name__ == "__main__":
    main()
