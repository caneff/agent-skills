import re
from pathlib import Path

from footgun_tokenize import commands, tokenize

PREFIX = {
    "if",
    "then",
    "else",
    "elif",
    "do",
    "while",
    "until",
    "!",
    "{",
    "sudo",
    "time",
    "env",
    "nohup",
    "exec",
    "command",
}


WRAPPERS = {"timeout", "nice", "stdbuf", "ionice"}
WRAPPER_ARG = re.compile(r"-.*|\d+[smhd]?$")
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
MAX_DEPTH = 5


def strip_prefix(words):
    """The list `words` without its leading prefix words: shell keywords (`PREFIX`),
    `VAR=value` assignments, `env` with its options, and wrappers (`timeout`, `nice`, ...)
    with their option words. What is left starts at the program being run."""
    while words:
        w = words[0]
        if Path(w).name == "env":
            words = words[1:]
            while words and (words[0].startswith("-") or "=" in words[0]):
                words = words[2 if words[0] in ("-u", "-C", "-S") else 1 :]
        elif w in PREFIX or re.match(r"[A-Za-z_][A-Za-z0-9_]*=", w):
            words = words[1:]
        elif Path(w).name in WRAPPERS:
            words = words[1:]
            while words and WRAPPER_ARG.match(words[0]):
                words = words[1:]
        else:
            break
    return words


def shell_c_call(words):
    """(shell name, option words, script) when `words` run `sh|bash|... -c`,
    else None. The `-c` may sit in a cluster (`-lc`, `-ec`)."""
    if not words or Path(words[0]).name not in SHELLS:
        return None
    opts, i, wants_script = [], 1, False
    while i < len(words) and words[i][:1] in ("-", "+"):
        w = words[i]
        opts.append(w)
        wants_script |= bool(re.fullmatch(r"-[A-Za-z]*c", w))
        if re.fullmatch(r"[-+][A-Za-z]*[oO]", w):  # `-o pipefail` takes a word
            i += 1
            opts += words[i : i + 1]
        i += 1
    if not wants_script or i >= len(words):
        return None
    return Path(words[0]).name, opts, words[i]


ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
# Set, either of these leaves a child bash without the function.
LOSING = ("BASH_ENV=", "POSIXLY_CORRECT=")


def prefix_of(words, rest):
    """The words run before `rest`, a tail of `words`."""
    return words[: len(words) - len(rest)]


def changes_bash_env(words):
    if all(ASSIGNMENT.match(w) for w in words):
        return any(w.startswith(LOSING) for w in words)
    rest = strip_prefix(words)
    return (
        bool(rest)
        and rest[0] in ("unset", "export")
        and any(w.split("=")[0] in ("BASH_ENV", "POSIXLY_CORRECT") for w in rest[1:])
    )


def drops_bash_env(skipped):
    names = [Path(w).name for w in skipped]
    if "sudo" in names or any(w.startswith(LOSING) for w in skipped):
        return True
    if "env" not in names:
        return False
    args = skipped[names.index("env") + 1 :]
    return any(
        a in ("-", "--ignore-environment", "--unset=BASH_ENV", "-uBASH_ENV")
        or re.fullmatch(r"-[0v]*i[0v]*", a)
        or (a in ("-u", "--unset") and args[i + 1 : i + 2] == ["BASH_ENV"])
        for i, a in enumerate(args)
    )


def reads_bash_env(name, opts):
    return name == "bash" and not any(
        o in ("--posix", "posix") or re.fullmatch(r"-[A-Za-z]*p[A-Za-z]*", o)
        for o in opts
    )


def scan_commands(scan, depth=0, ticks=None, reads=True, kept=True):
    """Every (words, piped, stdin, reads) in `scan`, including a `$(...)` body,
    the script of a `bash -c` and the words of an `eval`, which run as commands
    too. `reads`: the shell running that command read `BASH_ENV`; `kept`: the
    variable is still in its environment."""
    bodies, scripts = [], []
    for words, piped, stdin in commands(tokenize(scan, bodies, ticks)):
        yield words, piped, stdin, reads
        kept = kept and not changes_bash_env(words)
        rest = strip_prefix(words)
        if rest[:1] == ["eval"] and len(rest) > 1:
            scripts.append((" ".join(rest[1:]), reads, kept))
        call = shell_c_call(rest)
        if call:
            name, opts, script = call
            still = kept and not drops_bash_env(prefix_of(words, rest))
            scripts.append((script, still and reads_bash_env(name, opts), still))
    if depth < MAX_DEPTH:
        scripts += [(body, reads, kept) for body in bodies]
        for text, child_reads, child_kept in scripts:
            yield from scan_commands(text, depth + 1, ticks, child_reads, child_kept)


XARGS_VALUE = re.compile(
    r"-[0rtpox]*[adEILnPs]|--(arg-file|delimiter|max-args|max-procs|max-chars)"
)


def launched(words):
    """The command `words` finally runs, past prefixes, `xargs` and `job-run`."""
    while True:
        words = strip_prefix(words)
        name = Path(words[0]).name if words else ""
        if name == "job-run" and "--" in words:
            words = words[words.index("--") + 1 :]
        elif name == "xargs":
            i = 1
            while i < len(words) and words[i].startswith("-"):
                i += 2 if XARGS_VALUE.fullmatch(words[i]) else 1
            words = words[i:]
        else:
            return words


HEREDOC = re.compile(r"""(^|[^<])<<-?\s*(["'`]?)([A-Za-z_][A-Za-z0-9_]*)""")


def heredocs(command):
    """(the lines of `command` outside heredoc bodies, one (opener line, quoted
    delimiter, body lines) per heredoc). A body never closed runs to the end."""
    out, found, delim = [], [], None
    for line in command.split("\n"):
        if delim is not None:
            if line.strip() == delim:
                delim = None
            else:
                found[-1][2].append(line)
            continue
        out.append(line)
        for m in HEREDOC.finditer(line):
            # An arithmetic `((` still open before the `<<` makes it a shift.
            before = line[: m.start()] + m.group(1)
            if "((" in before and "))" not in before.rsplit("((", 1)[1]:
                continue
            delim = m.group(3)
            found.append((line, bool(m.group(2)), []))
            break
    return out, found


def strip_heredocs(command, expanded=None):
    """`command` without its heredoc bodies. A body whose delimiter is not
    quoted is expanded by bash, so when `expanded` is a list its lines are
    appended to it."""
    out, found = heredocs(command)
    if expanded is not None:
        for _, quoted, body in found:
            if not quoted:
                expanded.extend(body)
    return "\n".join(out)
