"""The `--c-scripts` and `--starts-job-run` readers of block-footguns.py."""

import re
from pathlib import Path

from footgun_shell import (
    MAX_DEPTH,
    PREFIX,
    WRAPPERS,
    shell_c_call,
    strip_heredocs,
    strip_prefix,
)
from footgun_tokenize import commands, tokenize

# The prefixes job-run's own `cmd_index` skips: behind any other, its `bash -c`
# job gets no pipefail.
JOB_PREFIXES = {"env", "nohup", "time", "command", "exec", "nice", "timeout"}


def job_hardens(words):
    """True when `job-run -- <words>` adds pipefail: bash behind JOB_PREFIXES."""
    rest = strip_prefix(words)
    skipped = words[: len(words) - len(rest)]
    other = (PREFIX | WRAPPERS) - JOB_PREFIXES
    return bool(rest) and Path(rest[0]).name == "bash" and not other & set(skipped)


def script_records(command, ident="-", flags="", shell="", depth=0, ids=None):
    """(id, flags, shell, text) for every `-c` script `command` runs and, last,
    for `command` itself under id `-`. Each text has its own `-c` script words
    replaced by `__script<id>__`, and a script comes before the text that runs
    it. `flags` holds `p` when the shell gets pipefail from its own options or
    from `job-run`, which adds it to a `bash -c` job (#1703), and `e` when its
    options set errexit."""
    ids = [0] if ids is None else ids
    command, nested, spans = strip_heredocs(command), [], []
    for words, _, _ in commands(tokenize(command, nested)):
        words = strip_prefix(words)
        job = bool(words) and Path(words[0]).name == "job-run" and "--" in words
        hardened = False
        if job:
            words = words[words.index("--") + 1 :]
            hardened = job_hardens(words)
            words = strip_prefix(words)
        call = shell_c_call(words)
        if not call or depth >= MAX_DEPTH:
            continue
        name, opts, script = call
        got = "p" if hardened or "pipefail" in opts else ""
        if "errexit" in opts or any(
            re.fullmatch(r"-[A-Za-z]*e[A-Za-z]*", o) for o in opts
        ):
            got += "e"
        child = str(ids[0])
        ids[0] += 1
        spans.append((script.span, child))
        yield from script_records(script, child, got, name, depth + 1, ids)
    for body in nested if depth < MAX_DEPTH else ():
        # A `$(...)` body's own text is already part of `command`: only the
        # scripts inside it are new.
        for record in script_records(body, "", "", "", depth + 1, ids):
            if record[0]:
                yield record
    for (start, end), child in sorted(spans, reverse=True):
        command = command[:start] + f"__script{child}__" + command[end:]
    yield ident, flags, shell, command


def starts_job_run(command, depth=0):
    """True when `command` is already under job-run (#2372): its first real
    command word, past assignments, `cd`, `command -v` checks and into a
    `bash -c`, is `job-run`; or a later command is `VAR=x job-run`."""
    first = True
    for words, _, _ in commands(tokenize(strip_heredocs(command), [])):
        if words[:2] == ["command", "-v"]:
            continue
        rest = strip_prefix(words)
        if not rest or rest[0] == "cd":
            continue
        if Path(rest[0]).name == "job-run" and (
            first or all("=" in w for w in words[: len(words) - len(rest)])
        ):
            return True
        call = shell_c_call(rest)
        if first and call and depth < MAX_DEPTH and starts_job_run(call[2], depth + 1):
            return True
        first = False
    return False
