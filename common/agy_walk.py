"""What a walk may read, and the check of what it did read.

A walk (`fresh-eyes --walk`, #2304) reads with tools anywhere on the box. `walk_settings`
hands `agy` per-session `permissions` that allow every read and command (commands: #2800) and
deny nothing (ruled 2026-12-14, #2637), so no read is stopped. After the run,
`agy_transcript.verify(walk_cwd=...)` refuses a transcript with a tool call or command line that
names a secret store (`secret_why`, its constants `SECRET_*` and `secret_name`; symlinks followed)
or a directory with one beneath it, after the model read it. The run's own saved output passes
(`own_output`). It reads a command line's words, not the shell: a secret a command reads without
naming it (a script, a glob that hides the name, `cd x && cat credentials`) is not seen.
"""

from __future__ import annotations

import os
import re
import shlex
from pathlib import Path

from agy_session import BRAIN

# Under each home (HOME, and each Windows user's under WINDOWS_USERS): directories and files
# holding a login, a key or a token. `~/.gemini` also holds the conversation transcripts,
# which hold the sentinels `agy_transcript.verify` checks.
SECRET_HOME_DIRS = (
    ".ssh",
    ".gnupg",
    ".aws",
    ".azure",
    ".kube",
    ".docker",
    ".config/gh",
    ".config/hub",
    ".config/gcloud",
    ".gemini",
    ".claude/sessions",  # one `.key` per live session: the messaging socket's secret
)
SECRET_HOME_FILES = (
    ".netrc",
    ".git-credentials",
    ".npmrc",
    ".pypirc",
    ".claude.json",
    ".claude/.credentials.json",
)
# The Windows homes of this WSL box: `~/.ssh` there is as much a secret as HOME's.
WINDOWS_USERS = Path("/mnt/c/Users")
# Absolute: the running `agy`'s own environment can hold tokens.
SECRET_ABS_DIRS = ("/proc",)
# By name, anywhere: a dotenv file, a credentials or token file, a key.
SECRET_NAME = re.compile(
    r"^\.env"
    r"|(^|[._-])(credentials?|tokens?)([._-]|$)"
    r"|\.(pem|key)$"
    r"|^id_(rsa|ed25519|ecdsa|dsa)",
    re.IGNORECASE,
)
# The tools that read: in a walk each call must name what it read, or the secret check never ran.
READING_TOOLS = ("read_file", "list_dir", "grep_search", "find_by_name")
# A source file named after what it handles (`auth/token.py`) holds code, not a credential. Not
# `.txt` or `.sh`: a `token.txt` is a token, and a `.env.py` stays a dotenv file (`secret_name`).
NOT_A_SECRET_SUFFIX = (".py", ".js", ".ts", ".md", ".rs", ".go", ".html", ".css")
# A directory named so holds secrets, whatever its files are called.
SECRET_DIR_NAME = re.compile(r"^(\.env.*|credentials?|tokens?)$", re.IGNORECASE)


# Tool calls name their target in one of these `args` (what `agy` 2026-12-06 writes: `Path`).
PATH_ARGS = ("Path", "AbsolutePath", "DirectoryPath", "SearchPath", "TargetFile")


def secret_name(name: str) -> bool:
    """Whether a file's own name marks it a secret (`SECRET_NAME`), a source file excepted
    (`NOT_A_SECRET_SUFFIX`); a `.key`, `.pem` or `.env*` is one whatever its suffix."""
    if not SECRET_NAME.search(name):
        return False
    lower = name.lower()
    return lower.startswith(".env") or not lower.endswith(NOT_A_SECRET_SUFFIX)


def homes() -> list[Path]:
    """HOME and each Windows user's home, where the `SECRET_HOME_*` lists apply."""
    try:
        windows = sorted(p for p in WINDOWS_USERS.iterdir() if p.is_dir())
    except OSError:  # not WSL, or the drive is not mounted
        windows = []
    return [Path.home(), *windows]


def own_output(path: Path, home: Path, cid: str | None) -> bool:
    """Whether `path` is where `agy` saved a long tool result of conversation `cid` under `home`
    (`agy` reads such a result back from there), with no symlink leading it elsewhere. The call
    that produced the result is in the same transcript, so it is checked itself."""
    return (
        cid is not None
        and path.name == "output.txt"
        and path.parent.name.isdigit()
        and path.parent.parent == home / BRAIN / cid / ".system_generated" / "steps"
        and os.path.realpath(path) == str(path)
    )


# `os.path` here and below on purpose: `Path.expanduser` raises on `~nosuchuser` and `is_dir` on an
# overlong name, and a command line's words hold both.
def secret_why(path: str, cwd: str, cid: str | None, own_records: bool) -> str | None:
    """Why `path` (as a tool call names it: `~` expanded, a relative one taken from `cwd`) is a
    secret store, or None. Both the spelled path and what it resolves to are read, so a symlink
    named innocently does not hide one. `cid` is the run's own conversation (`own_output`);
    `own_records` passes every file `agy` keeps of that conversation."""
    spelled = Path(os.path.normpath(Path(cwd) / os.path.expanduser(path)))  # noqa: PTH111
    for candidate in (spelled, Path(os.path.realpath(spelled))):
        for top in SECRET_ABS_DIRS:
            if candidate.is_relative_to(top):
                return f"under {top}"
        for home in homes():
            for rel in SECRET_HOME_DIRS:
                if candidate.is_relative_to(home / rel) and not (
                    own_output(candidate, home, cid)
                    or (
                        own_records
                        and cid is not None
                        and candidate.is_relative_to(home / BRAIN / cid)
                    )
                ):
                    return f"under {home / rel}"
            for rel in SECRET_HOME_FILES:
                if candidate == home / rel:
                    return f"{home / rel}"
        if secret_name(candidate.name):
            return f"named {candidate.name}"
        for parent in candidate.parents:
            if SECRET_DIR_NAME.match(parent.name):
                return f"under a directory named {parent.name}"
    return None


def spans_secret(path: str, cwd: str) -> str | None:
    """Why a directory `path` is too wide to name in a tool call: a secret store of
    `SECRET_HOME_*` lies beneath it, so a search or listing of it could read one without any
    call naming it. None for a file, or a directory with none beneath."""
    spelled = Path(os.path.normpath(Path(cwd) / os.path.expanduser(path)))  # noqa: PTH111
    for candidate in {spelled, Path(os.path.realpath(spelled))}:
        if not os.path.isdir(  # noqa: PTH112
            candidate
        ):  # never raises, whatever a command's word holds
            continue
        for home in homes():
            for rel in (*SECRET_HOME_DIRS, *SECRET_HOME_FILES):
                if (home / rel).is_relative_to(candidate) and home / rel != candidate:
                    return f"{home / rel} lies beneath it"
    return None


def walk_settings() -> dict:
    """The `--settings` of a walk: every read and command allowed. No `deny`, so the user's own
    stays (why `command(*)`: docs/research/agy-headless-cli-reference.md, section 12)."""
    return {"permissions": {"allow": ["command(*)", "read_file(*)"]}}


def command_paths(line: str, cwd: str) -> list[str]:
    """The words of a shell command line that could name a file: one starting `/`, `~` or `.`,
    one that exists from `cwd`, one with a `/`, or a secret's own name (`credentials.json`,
    `id_rsa`). A relative `token` or `api/token` that does not exist is a search pattern, not a
    file. Variables are expanded to decide."""
    lexer = shlex.shlex(
        line.replace("`", " ").replace("\n", " ; "), posix=True, punctuation_chars=True
    )
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        words = list(lexer)
    except ValueError:  # an unclosed quote: still read the words
        words = line.replace('"', " ").replace("'", " ").split()
    paths = []
    for written in (w for word in words for w in word.split("=")):
        word = os.path.expandvars(written)
        if not word or "\0" in word:
            continue
        name = word.rsplit("/", 1)[-1]
        # `token` and `api/token` are as often a search pattern as a file
        bare = secret_name(name) and not ("." in name or name.startswith("id_"))
        if (
            word.startswith(("/", "~", "."))
            or os.path.exists(os.path.join(cwd, word))  # noqa: PTH110, PTH118
            or ("/" in word and not bare)
            or (secret_name(name) and not bare)
        ):
            paths.append(written)  # as typed, so a refusal names what the model wrote
    return paths


def other_paths(args: dict) -> list[str]:
    """The values under any other argument that are plainly a path (`/`, `~` or a `file://` URL,
    on one line), so a tool no transcript has shown yet is still checked for what it names."""
    return [
        value.removeprefix("file://")
        for key, value in args.items()
        if key not in (*PATH_ARGS, "CommandLine")
        and isinstance(value, str)
        and "\n" not in value
        and value.startswith(("/", "~", "file://"))
    ]


def secret_read(
    calls: list, cwd: str, cid: str | None = None, own_records: bool = False
) -> str | None:
    """Why some tool call of a walk ({"name", "args"} dicts from the transcript) is not shown to
    stay out of every secret store, or None. No tool is refused for its name (#2351). A path
    argument, a `run_command`'s command line and any other value that is plainly a path
    (`other_paths`) are read with `secret_why` and `spans_secret` from `cwd`; a reading tool that
    names no path, or a command with no command line, is refused: an absent answer is never a
    clean one. The run may read back its own saved output: `cid` is its conversation, taken from
    the run and never from a path (`own_output`). With `own_records` a None says that no
    call names a store but in `agy`'s records of this same run, which hold only what its calls,
    all read here, brought in."""
    unshown = "so it is not shown to read no secret store"
    for call in calls:
        if not isinstance(call, dict):
            call = {}
        name = call.get("name")
        if not isinstance(name, str) or not name.strip():
            return f"a tool call names no tool, {unshown}"
        args = call.get("args")
        args = args if isinstance(args, dict) else {}
        paths = [args[k] for k in PATH_ARGS if k in args]
        if name == "run_command":
            line = args.get("CommandLine")
            if not isinstance(line, str) or not line.strip():
                return f"the run_command tool call names no command, {unshown}"
            paths += command_paths(line, cwd)
        elif name in READING_TOOLS and not paths:
            return f"the {name} tool call names no path, {unshown}"
        for path in paths + other_paths(args):
            if not isinstance(path, str) or not path.strip() or "\0" in path:
                return (
                    f"the {name} tool call has an unresolvable path {path!r}, {unshown}"
                )
            read = os.path.expandvars(path)
            why = secret_why(read, cwd, cid, own_records) or spans_secret(read, cwd)
            if why:
                return f"a {name} call names {path}, a secret store ({why})"
    return None
