"""A red seam run compared with the same command on main (#2622): which of its failures were
already red there, and which only the PR's tree shows. The contract: `drain/CONTRACT.md`.

By hand, from the primary checkout, after the merge-step run went red (`merge-seam.md`):
`main_red.py --root . --main origin/<default> --head <sha> --command "<cmd>" --log <red run's
output>`, which prints the same split.

main's run is not plain main: a command narrowed by the diff would select nothing there and pass.
It is main plus one commit that marks each path the PR changes as changed without altering what it
does (the executable bit set, or one newline on a file that already has it), so `origin/<default>`
differs from it in the PR's paths. A path the PR adds is not on main and is left out.
"""

import argparse
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / "common"))

import scratch_run
import shellcmd
from scratch_run import one_line

# `FAIL <name>` / `PASS <name>`: what `tests/all.sh`, a `node --test` reporter and a scenario
# report print. The name ends before a ` — <detail>` and before a trailing `(<time> ...)`.
_RESULT = re.compile(r"^(FAIL|PASS):?[ \t]+(.+?)[ \t]*$", re.MULTILINE)
_TIMING = re.compile(r"\s*\([^()]*\d(?:\.\d+)?m?s\b[^()]*\)$")
NAMES_SHOWN = 8
NOT_NOW = 75


def results(text):
    """`(failed, passed)` names in a run's output, in first-seen order."""
    found = {"FAIL": {}, "PASS": {}}
    for kind, rest in _RESULT.findall(text):
        name = _TIMING.sub("", rest.split(" — ")[0]).strip()
        if name:
            found[kind][name] = None
    return list(found["FAIL"]), list(found["PASS"])


def marked_main(root, main, head):
    """The sha of main plus one commit that marks the paths `head` changes as changed."""
    paths = shellcmd.git(
        ["diff", "--name-only", "--no-renames", "-z", f"{main}...{head}"], cwd=root
    ).stdout.split("\0")
    scratch = tempfile.mkdtemp(prefix="main-red-")
    with shellcmd.scratch_worktree(root, main, scratch):
        for path in filter(None, paths):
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
            ["commit", "-q", "--no-verify", "--allow-empty", "-m", "main, PR paths marked"],
            cwd=scratch,
        )
        return shellcmd.git(["rev-parse", "HEAD"], cwd=scratch).stdout.strip()


def names(items):
    shown = ", ".join(items[:NAMES_SHOWN])
    more = len(items) - NAMES_SHOWN
    return f"{shown} (+{more} more)" if more > 0 else shown


def split(failed, main_code, main_text, main):
    """`(line, on_main)`: what a red run whose output named `failed` owes to main, whose run of
    the same command exited `main_code` printing `main_text`."""
    sha = main[:12]
    if main_code == NOT_NOW:
        return f"main not checked: its run at {sha} exited {NOT_NOW} (not now)", []
    main_failed, main_passed = results(main_text)
    if not main_code:
        if not failed:
            return f"the same command passes on main {sha}", []
        return f"red only on the PR: {names(failed)} (main's run at {sha} passed)", []
    if not failed:
        return (
            f"the command also fails on main {sha}; the PR's run prints no `FAIL <name>` "
            "line to compare",
            [],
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
    return "; ".join(parts), on_main


def compare(root, main, head, command, pr_text, log, timeout, env=""):
    """`(line, on_main, main_failed)` for a red run of `command` on `head` merged into `main`
    whose output was `pr_text`. main's run writes to `log`; `env` is shell run before the
    command. A main run that cannot be made is said, never read as main passing."""
    failed, _ = results(pr_text)
    code = 0
    try:
        scratch_run.run_in_scratch_tree(
            root, marked_main(root, main, head), env + command, log, timeout
        )
    except scratch_run.ScratchError as exc:
        if exc.code is None:
            return f"main not checked: {one_line(exc, 150)}", [], False
        code = exc.code
    except (shellcmd.CmdError, OSError) as exc:
        return f"main not checked: {one_line(exc, 150)}", [], False
    try:
        text = Path(log).read_text(errors="replace")
    except OSError as exc:
        return f"main not checked: {one_line(exc, 150)}", [], False
    line, on_main = split(failed, code, text, main)
    return line, on_main, code not in (0, NOT_NOW)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    for flag in ("--root", "--main", "--head", "--command", "--log"):
        parser.add_argument(flag, required=True)
    args = parser.parse_args(argv)
    sha = shellcmd.git(["rev-parse", args.main], cwd=args.root).stdout.strip()
    with tempfile.NamedTemporaryFile(prefix="main-red-", suffix=".log", delete=False) as f:
        main_log = f.name
    line, _, _ = compare(
        args.root,
        sha,
        args.head,
        args.command,
        Path(args.log).read_text(errors="replace"),
        main_log,
        3 * 60 * 60,
    )
    print(line)
    print(f"main's run: {main_log}")


if __name__ == "__main__":
    main()
