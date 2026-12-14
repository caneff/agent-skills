#!/usr/bin/env python3
"""Footgun guard (PreToolUse, Bash): refuse five command shapes that destroy,
hang or get denied, and say what to run instead. Exit 2 with the reason on
stderr blocks; every other path of the guard exits 0.

It is also the shell reader for three other hooks, each reading a command on
stdin: `--c-scripts` prints the `-c` scripts for flag-masked-exit.sh
(`script_records` gives the format), `--starts-job-run` exits 0 or 3 for
wrap-background-jobs.sh (`starts_job_run`), and `--git-hook-bypass` exits 3 or
0 for block-dangerous-git.sh (`hook_bypass`, #2421).

1. A bare `rg` the shell function cannot reach (#1860, #2377). `rg <pattern>`
   with no path reads stdin when stdin is not a tty, and the harness's stdin is
   a socket, so the call hangs until its timeout (a controller sat mid-merge
   about 6 hours). The script `BASH_ENV` names defines an `rg` function that
   gives the real rg /dev/null there, so a plain command word `rg` in a bash
   that reads `BASH_ENV` passes. Refused, when `rg` has no path operand and
   nothing supplies its stdin (a pipe into it, `<`, `<<<`, a heredoc): another
   program starts it (`xargs`, `env`, `timeout`, `nohup`, `sudo`, `command`,
   `exec`, `job-run`), it is a path (`/usr/bin/rg`), its shell reads no
   `BASH_ENV` (`sh -c`, `dash -c`, `bash -p`, `env -i bash`, or after `unset
   BASH_ENV` or a `POSIXLY_CORRECT=`), or this harness's
   `BASH_ENV` defines no such function (Antigravity), which refuses every bare
   call. `--files` and the version/help flags read no pattern and never stdin,
   so they pass.

2. A truncate-then-read `open()` (#1704). `open(p,'w').write(open(p).read())`
   empties p when the first `open` runs, before the read. Refused when a
   Python `open(P, <mode with w>)` is followed, in the same statement (a
   `with` header's statement includes its body), by a reading `open(P ...)`
   of the same literal argument. Read into a variable first, then write. A
   read of a differently spelled path, or after the statement ends, is not
   seen: this guard stops a drifting agent, not a determined one.

3. A backtick command substitution (#1923). Claude Code's built-in safety check
   cannot parse the legacy form, so it refuses the whole call as a possible
   dangerous `rm` even when nothing is removed (`$((`date +%s`-started))`).
   Refused when a backtick pair bash would run sits in a command, in double
   quotes, in a `$(...)` body, in a `bash -c` script or in an unquoted-delimiter
   heredoc body, with the `$(...)` rewrite in the message. A backtick in single
   quotes, a quoted-delimiter heredoc, a comment or after a backslash is text
   and passes.

4. A command that replaces the `~/.claude/settings.json` symlink (#2047). That
   path links into `flow/claude/settings.json`; `mv`, `install`, `ln`,
   `cp --remove-destination` and `sed -i` / `perl -i` (without sed's
   `--follow-symlinks`) put a plain file where the link was and detach the
   live config from the repo. Refused when the destination operand is that path,
   written literally, as `~/`, `$HOME/` or `${HOME}/`, or as the `~/.claude`
   directory a `settings.json` is moved into. Plain `cp`, a redirect, and any
   edit of the real file under `flow/claude/` write through the link and pass.
   A relative spelling after a `cd` is not seen.

5. `pkill -f` (#2626). It matches whole command lines, and the shell running
   the call holds the pattern in its own, so it kills that shell (exit 144).
   Refused: `-f`, alone or in a cluster, or `--full`, on a `pkill` that runs,
   behind a launcher and its options or in a heredoc fed to a shell too; and
   on a `pgrep` in a call that also runs `kill`, which signals the same
   shell. A `pgrep -f` that only lists passes.

A failure of the guard itself is said out loud (a systemMessage, exit 0): a
guard that crashed quietly would read as a command with nothing wrong in it.
It does not block on its own fault, since none of these shapes is a loss that
justifies refusing every Bash call.
"""

import json
import os
import re
import sys
from pathlib import Path

# ---- shell tokenizer: words and operators, quotes and comments understood ----

# Longest first, so `<<<` is not read as `<<` then `<`.
OPERATORS = (
    "<<<",
    "<<-",
    "&&",
    "||",
    "|&",
    ";;",
    "<<",
    ">>",
    ">&",
    "&>",
    "<&",
    "|",
    ";",
    "&",
    "(",
    ")",
    "<",
    ">",
)
SEPARATORS = {"&&", "||", "|&", "|", ";", ";;", "&", "(", ")", "\n"}
PIPES = {"|", "|&"}
STDIN_OPS = {"<", "<<", "<<-", "<<<", "<&"}
REDIRECTS = STDIN_OPS | {">", ">>", ">&", "&>"}


def close_paren(s, start):
    """The index of the `)` closing a `$(` whose body starts at `start`, or
    len(s) when it never closes. A paren in quotes or after a backslash is
    text, so `$(printf '(')` closes at its own `)`."""
    depth, i, n = 1, start, len(s)
    while i < n:
        c = s[i]
        if c == "\\":
            i += 2
            continue
        if c == "'":
            j = s.find("'", i + 1)
            if j < 0:
                return n
            i = j + 1
            continue
        if c == '"':
            j = i + 1
            while j < n and s[j] != '"':
                j += 2 if s[j] == "\\" else 1
            if j >= n:
                return n
            i = j + 1
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return n


class Word(str):
    """A word token, with the (start, end) of its source text in `span`."""


def tokenize(s, nested, ticks=None):
    """[(kind, text)], kind 'w' (a word, quotes removed) or 'o' (an operator;
    a newline outside quotes is the operator '\\n'). A `$(...)` or backtick
    body is part of the word it sits in (`rg x $(git ls-files)` names a path)
    and is appended to `nested` as text to scan as commands of its own; an
    backtick body, unquoted or inside double quotes, is also appended to
    `ticks`, when given."""
    out, cur, n, i, start = [], None, len(s), 0, 0

    def flush():
        nonlocal cur
        if cur is not None:
            word = Word(cur)
            word.span = (start, min(i, n))
            out.append(("w", word))
            cur = None

    while i < n:
        c = s[i]
        if cur is None:
            start = i
        if c in " \t\r":
            flush()
        elif c == "\n":
            flush()
            out.append(("o", "\n"))
        elif c == "#" and cur is None:
            while i < n and s[i] != "\n":
                i += 1
            continue
        elif c == "\\":
            if i + 1 < n and s[i + 1] != "\n":
                cur = (cur or "") + s[i + 1]
            i += 2
            continue
        elif c == "'":
            j = s.find("'", i + 1)
            j = n if j < 0 else j
            cur = (cur or "") + s[i + 1 : j]
            i = j + 1
            continue
        elif c == '"':
            j, buf = i + 1, ""
            while j < n and s[j] != '"':
                if s[j] == "\\" and j + 1 < n:
                    j += 1
                elif s[j] == "$" and s[j + 1 : j + 2] == "(":
                    # A `$(...)` body is a script of its own, where quotes count
                    # again: `"$(printf 'a `x` b')"` holds no substitution.
                    end = close_paren(s, j + 2)
                    if end >= n:
                        # Never closed: read on as plain double-quoted text,
                        # so the string still ends at its own `"`.
                        buf += s[j]
                        j += 1
                        continue
                    nested.append(s[j + 2 : end])
                    buf += "$x"
                    j = end + 1
                    continue
                elif s[j] == "`" and ticks is not None:
                    end = s.find("`", j + 1)
                    end = n if end < 0 else end
                    ticks.append(s[j + 1 : end])
                    buf += s[j : end + 1]
                    j = end + 1
                    continue
                buf += s[j]
                j += 1
            cur = (cur or "") + buf
            i = j + 1
            continue
        elif c == "`" or (c == "$" and s[i + 1 : i + 2] == "("):
            start = i + (1 if c == "`" else 2)
            if c == "`":
                end = s.find("`", start)
                end = n if end < 0 else end
            else:
                end = close_paren(s, start)
            nested.append(s[start:end])
            if c == "`" and ticks is not None:
                ticks.append(s[start:end])
            cur = (cur or "") + "$x"
            i = end + 1
            continue
        else:
            op = next((o for o in OPERATORS if s.startswith(o, i)), None)
            if op:
                # `2>&1`: the digits are a file descriptor, not an operand.
                if cur is not None and cur.isdigit() and op[0] in "<>":
                    cur = None
                flush()
                out.append(("o", op))
                i += len(op)
                continue
            cur = (cur or "") + c
        i += 1
    flush()
    return out


def commands(tokens):
    """Yield (words, piped_in, stdin_supplied) per simple command."""
    words, piped, stdin, prev_pipe, skip = [], False, False, False, False

    def done():
        nonlocal words, piped, stdin, skip
        if words:
            yield (words, piped, stdin)
        words, piped, stdin, skip = [], False, False, False

    for kind, text in tokens:
        if kind == "o" and text in SEPARATORS:
            yield from done()
            prev_pipe = text in PIPES
            continue
        if not words and not stdin:
            piped = prev_pipe
        if kind == "o":
            if text in REDIRECTS:
                skip = True  # the next word is the redirect's target
                stdin = stdin or text in STDIN_OPS
            continue
        if skip:
            skip = False
            continue
        words.append(text)
    yield from done()


# ---- guard 1: bare rg ----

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
# rg flags that take a value as their own word (the short ones, and the long
# ones given without `=`).
SHORT_VALUE = set("efgtTmACBjEMrd")
LONG_VALUE = {
    "--regexp",
    "--file",
    "--glob",
    "--iglob",
    "--type",
    "--type-not",
    "--type-add",
    "--max-count",
    "--after-context",
    "--before-context",
    "--context",
    "--threads",
    "--replace",
    "--max-columns",
    "--max-depth",
    "--maxdepth",
    "--max-filesize",
    "--encoding",
    "--colors",
    "--sort",
    "--sortr",
    "--engine",
    "--ignore-file",
    "--pre",
    "--pre-glob",
    "--path-separator",
    "--context-separator",
    "--dfa-size-limit",
    "--regex-size-limit",
    "--field-match-separator",
    "--field-context-separator",
    "--hyperlink-format",
}
PATTERN_FLAGS = {"--regexp", "--file"}
NO_SEARCH = {
    "--files",
    "--type-list",
    "--help",
    "-h",
    "--version",
    "-V",
    "--pcre2-version",
    "--generate",
}


# Wrappers that run the next command with their own options before it.
WRAPPERS = {"timeout", "nice", "stdbuf", "ionice"}
WRAPPER_ARG = re.compile(r"-.*|\d+[smhd]?$")
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
MAX_DEPTH = 5  # how deep a script inside a script is followed


def strip_prefix(words):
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


def rg_is_bare(args):
    """True when these rg arguments name no path to search."""
    positionals, has_pattern_flag, i = 0, False, 0
    while i < len(args):
        a = args[i]
        i += 1
        if a in NO_SEARCH:
            return False
        if a == "--":
            positionals += len(args) - i
            break
        if a.startswith("--"):
            name = a.split("=", 1)[0]
            has_pattern_flag |= name in PATTERN_FLAGS
            if name in LONG_VALUE and "=" not in a:
                i += 1
        elif a.startswith("-") and len(a) > 1:
            for k, ch in enumerate(a[1:], 1):
                if ch in SHORT_VALUE:
                    has_pattern_flag |= ch in "ef"
                    if k == len(a) - 1:
                        i += 1  # the value is the next word
                    break  # else the rest of the cluster is the value
        else:
            positionals += 1
    return positionals <= (0 if has_pattern_flag else 1)


ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
# Set, either of these leaves a child bash without the function.
LOSING = ("BASH_ENV=", "POSIXLY_CORRECT=")


def prefix_of(words, rest):
    """The words run before `rest`, a tail of `words`."""
    return words[: len(words) - len(rest)]


def changes_bash_env(words):
    """True when this command leaves later child shells without `BASH_ENV`:
    a bare assignment, or `unset` / `export` of it or of posix mode."""
    if all(ASSIGNMENT.match(w) for w in words):
        return any(w.startswith(LOSING) for w in words)
    rest = strip_prefix(words)
    return (
        bool(rest)
        and rest[0] in ("unset", "export")
        and any(w.split("=")[0] in ("BASH_ENV", "POSIXLY_CORRECT") for w in rest[1:])
    )


def drops_bash_env(skipped):
    """True when the words run before a shell take `BASH_ENV` away from it."""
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
    """True when the `<name> <opts> -c` shell reads `BASH_ENV`: bash, outside
    privileged and posix mode."""
    return name == "bash" and not any(
        o in ("--posix", "posix") or re.fullmatch(r"-[A-Za-z]*p[A-Za-z]*", o)
        for o in opts
    )


def scan_commands(scan, depth=0, ticks=None, reads=True, kept=True):
    """Every (words, piped, stdin, reads) in `scan`, including a `$(...)` body
    and the script of a `bash -c`, which run as commands too. `reads` is true
    when the shell running that command read `BASH_ENV`; `kept`, when the
    variable is still in its environment."""
    bodies, scripts = [], []
    for words, piped, stdin in commands(tokenize(scan, bodies, ticks)):
        yield words, piped, stdin, reads
        kept = kept and not changes_bash_env(words)
        rest = strip_prefix(words)
        call = shell_c_call(rest)
        if call:
            name, opts, script = call
            still = kept and not drops_bash_env(prefix_of(words, rest))
            scripts.append((script, still and reads_bash_env(name, opts), still))
    if depth < MAX_DEPTH:
        scripts += [(body, reads, kept) for body in bodies]
        for text, child_reads, child_kept in scripts:
            yield from scan_commands(text, depth + 1, ticks, child_reads, child_kept)


# Prefix words after which bash itself still runs the next word, so a function
# of that name wins. Every other prefix or wrapper starts a program.
KEYWORDS = PREFIX - {"sudo", "env", "nohup", "exec", "command"}
# An xargs option cluster whose value is the next word.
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


def function_defined():
    """True when the script this harness's `BASH_ENV` names defines the `rg`
    function. Unset, unreadable or without it, no bare rg is safe."""
    path = os.environ.get("BASH_ENV")
    if not path:
        return False
    try:
        text = Path(path).read_text(errors="replace")
    except OSError:
        return False
    return bool(re.search(r"^\s*function rg\b", text, re.M))


def bare_rg(scan):
    """Why some bare rg in `scan` cannot reach the `rg` function, or None."""
    if not re.search(r"(^|[^A-Za-z0-9_.-])rg([^A-Za-z0-9_.-]|$)", scan):
        return None
    defined = function_defined()
    for words, piped, stdin, reads in scan_commands(scan):
        rest = launched(words)
        if not rest or Path(rest[0]).name != "rg":
            continue
        if piped or stdin or not rg_is_bare(rest[1:]):
            continue
        starters = [
            Path(w).name
            for w in prefix_of(words, rest)
            if w not in KEYWORDS and not ASSIGNMENT.match(w)
        ]
        if not defined:
            return "BASH_ENV here defines no `rg` function"
        if "xargs" in starters:
            return "xargs reads the harness's stdin, which never closes"
        if starters:
            return f"`{starters[0]}` starts it, so the `rg` function is skipped"
        if rest[0] != "rg":
            return "a path skips the `rg` function"
        if not reads:
            return "its shell reads no BASH_ENV, so it has no `rg` function"
    return None


def backtick_bodies(scan):
    """The text between each unquoted backtick pair in `scan`."""
    ticks = []
    for _ in scan_commands(scan, ticks=ticks):
        pass
    return ticks


def runs_python(scan):
    """True when some command in `scan` is a Python interpreter (`python3 -`,
    `uv run python`): only then is text shaped like `open(p,'w')` code. A
    commit message or an issue body that quotes the shape runs nothing."""
    for words, _, _, _ in scan_commands(scan):
        words = strip_prefix(words)
        if any(re.fullmatch(r"python[0-9.]*", Path(w).name) for w in words[:3]):
            return True
    return False


# ---- guard 2: truncate-then-read open() ----

OPEN_ARG = r"(?P<arg>[^,()]*(?:\([^()]*\)[^,()]*)*?)"
OPEN_CALL = re.compile(r"\bopen\(\s*" + OPEN_ARG + r"\s*[,)]")
WRITE_OPEN = re.compile(
    r"""\bopen\(\s*"""
    + OPEN_ARG
    + r"""\s*,\s*(?:mode\s*=\s*)?['"](?P<mode>[^'"]*)['"]"""
)
MODE_LITERAL = re.compile(r"""['"]([rwaxbt+U]+)['"]""")


def norm(arg):
    return re.sub(r"""\s+|['"]""", "", arg)


def statement_tail(text, start):
    """Text from `start` to the end of its statement: a top-level `;` or a
    newline outside brackets. A header ending in `:` (a `with`) takes the
    lines indented deeper than the header's line."""
    depth, i, n = 0, start, len(text)
    while i < n:
        c = text[i]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth = max(0, depth - 1)
        elif c == ";" and depth == 0:
            return text[start:i]
        elif c == "\n" and depth == 0:
            break
        i += 1
    head = text[start:i]
    if not head.rstrip().endswith(":"):
        return head
    line_start = text.rfind("\n", 0, start) + 1
    indent = len(text[line_start:]) - len(text[line_start:].lstrip(" \t"))
    body = [head]
    for line in text[i + 1 :].split("\n"):
        if line.strip() and len(line) - len(line.lstrip(" \t")) <= indent:
            break
        body.append(line)
    return "\n".join(body)


def reads_after_truncate(command):
    if "open(" not in command:
        return None
    # `python3 -c "open(p,\"w\")"`: the shell's quoting layer is not python's.
    text = command.replace('\\"', '"').replace("\\'", "'")
    for m in WRITE_OPEN.finditer(text):
        if "w" not in m.group("mode"):
            continue
        arg = norm(m.group("arg"))
        if not arg:
            continue
        tail = statement_tail(text, m.end())
        for r in OPEN_CALL.finditer(tail):
            if norm(r.group("arg")) != arg:
                continue
            call_end = tail.find(")", r.start())
            call = tail[r.start() : call_end + 1 if call_end >= 0 else None]
            mode = MODE_LITERAL.search(call)
            if mode and re.search(r"[wax]", mode.group(1)):
                continue
            return m.group("arg").strip()
    return None


# ---- heredocs: a body is data, not a command ----

HEREDOC = re.compile(r"""(^|[^<])<<-?\s*(["'`]?)([A-Za-z_][A-Za-z0-9_]*)""")


def strip_heredocs(command, expanded=None):
    """`command` without its heredoc bodies. A body whose delimiter is not
    quoted is expanded by bash, so when `expanded` is a list its lines are
    appended to it."""
    out, delim, quoted = [], None, True
    for line in command.split("\n"):
        if delim is not None:
            if line.strip() == delim:
                delim = None
            elif not quoted and expanded is not None:
                expanded.append(line)
            continue
        out.append(line)
        for m in HEREDOC.finditer(line):
            # An arithmetic `((` still open before the `<<` makes it a shift.
            before = line[: m.start()] + m.group(1)
            if "((" in before and "))" not in before.rsplit("((", 1)[1]:
                continue
            delim, quoted = m.group(3), bool(m.group(2))
            break
    return "\n".join(out)


# ---- guard 4: replacing the settings.json symlink ----

HOME_FORMS = ("~/", "$HOME/", "${HOME}/")


def is_settings_link(word):
    """True when `word` spells ~/.claude/settings.json (text only: realpath
    would resolve the link, and the real file is the allowed target)."""
    home = str(Path("~").expanduser())
    for form in HOME_FORMS:
        if word.startswith(form):
            word = home + "/" + word[len(form) :]
            break
    return os.path.normpath(word) == str(Path(home) / ".claude" / "settings.json")


def in_place_flag(arg, value_flags):
    """True when a short-option cluster or `--in-place` asks for in-place edit.
    `value_flags` are the letters whose value is the rest of the cluster
    (`-es/i/x/`, `-Mstrict`), so an `i` after one is text, not the flag."""
    if arg.startswith("--"):
        return arg.split("=", 1)[0] == "--in-place"
    if not arg.startswith("-") or len(arg) < 2:
        return False
    for ch in arg[1:]:
        if ch == "i":
            return True
        if ch in value_flags:
            return False
    return False


def destinations(args):
    """The paths a mv/install/ln/cp writes: the last operand, plus each source's
    name inside it in case it is a directory, or each source's name inside the
    `-t DIR` directory (`-t` may sit in a cluster, `-vt DIR`)."""
    ops, target, i = [], None, 0
    while i < len(args):
        a = args[i]
        i += 1
        if a == "--":
            ops += args[i:]
            break
        if a in ("-t", "--target-directory"):
            target = args[i] if i < len(args) else None
            i += 1
        elif a.startswith("--target-directory="):
            target = a.split("=", 1)[1]
        elif a.startswith("-") and not a.startswith("--") and "t" in a[1:]:
            rest = a[a.index("t", 1) + 1 :]
            if rest:
                target = rest
            else:
                target = args[i] if i < len(args) else None
                i += 1
        elif a.startswith("-") and len(a) > 1:
            continue
        else:
            ops.append(a)
    if target is not None:
        return [target.rstrip("/") + "/" + Path(o).name for o in ops]
    if len(ops) < 2:
        return []  # a lone operand is a source (`ln -s x` links in the cwd)
    last = ops[-1]
    return [last] + [last.rstrip("/") + "/" + Path(o).name for o in ops[:-1]]


def replaces_settings_link(scan):
    """True when a command in `scan` replaces the settings.json symlink."""
    if "settings.json" not in scan:
        return False
    for words, _, _, _ in scan_commands(scan):
        words = strip_prefix(words)
        if not words:
            continue
        name, args = Path(words[0]).name, words[1:]
        if name in ("mv", "install", "ln"):
            hit = any(is_settings_link(d) for d in destinations(args))
        elif name == "cp":
            hit = "--remove-destination" in args and any(
                is_settings_link(d) for d in destinations(args)
            )
        elif name == "sed":
            hit = (
                any(in_place_flag(a, "efl") for a in args)
                and "--follow-symlinks" not in args
                and any(is_settings_link(a) for a in args)
            )
        elif name == "perl":
            hit = any(in_place_flag(a, "eEMmIxdDF") for a in args) and any(
                is_settings_link(a) for a in args
            )
        else:
            hit = False
        if hit:
            return True
    return False


# ---- guard 5: pkill -f ----

# pkill's short options whose value is the rest of the word, else the next one.
PKILL_VALUE = set("dFgGPrstuU")


def matches_full_line(args):
    """True when these pkill arguments hold `-f` or `--full`."""
    i = 0
    while i < len(args):
        a = args[i]
        i += 1
        if a == "--":
            return False
        if a.startswith("--"):
            if len(a) > 2 and "--full".startswith(a):
                return True
        # `-HUP` is a signal, not a cluster with `-U` in it.
        elif a.startswith("-") and not re.fullmatch(r"-[A-Z0-9+]{2,}", a):
            for k, ch in enumerate(a[1:], 1):
                if ch == "f":
                    return True
                if ch in PKILL_VALUE:
                    if k == len(a) - 1:
                        i += 1
                    break
    return False


# Programs and keywords that run the command named after their options.
LAUNCHERS = PREFIX | WRAPPERS | {"setsid", "watch", "xargs", "job-run"}


def args_of(words, name):
    """The arguments of `name` when this simple command runs it, else None.
    Every word before it must be a launcher, an option, the word after an
    option (taken as its value), a number or an assignment, so
    `sudo -u root pkill` runs pkill and `timeout 5 grep pkill` does not."""
    after_option = False
    for i, w in enumerate(words):
        if Path(w).name == name:
            return words[i + 1 :]
        if w.startswith("-"):
            after_option = True
            continue
        if not (
            after_option
            or Path(w).name in LAUNCHERS
            or WRAPPER_ARG.match(w)
            or ASSIGNMENT.match(w)
        ):
            return None
        after_option = False
    return None


def full_match_kill(command, depth=0):
    """"pkill" or "pgrep" when `command` runs `pkill -f`, or `pgrep -f` beside
    a `kill`, else None."""
    if "pkill" not in (bare := re.sub(r"""[\\'"]""", "", command)) and (
        "pgrep" not in bare
    ):
        return None
    listed, kills, shell_stdin = False, False, False
    for words, _, stdin, _ in scan_commands(strip_heredocs(command)):
        args = args_of(words, "pkill")
        if args is not None and matches_full_line(args):
            return "pkill"
        args = args_of(words, "pgrep")
        listed = listed or (args is not None and matches_full_line(args))
        kills = kills or args_of(words, "kill") is not None
        rest = launched(words)
        shell_stdin = shell_stdin or (
            stdin and bool(rest) and Path(rest[0]).name in SHELLS
        )
    if listed and kills:
        return "pgrep"
    # A heredoc fed to a shell is commands, not data.
    body = command.partition("\n")[2]
    if shell_stdin and body and depth < MAX_DEPTH:
        return full_match_kill(body, depth + 1)
    return None


# ---- readers for the other hooks ----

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


# `--git-hook-bypass` (#2421): the commit-identity guard is a git hook.

# git's global options whose value is the next word.
GIT_GLOBAL_TAKES_VALUE = {
    "-C",
    "--git-dir",
    "--work-tree",
    "--namespace",
    "--exec-path",
}
# `git commit` options whose value is the next word, so a `-n` there is text.
# The short ones: a required value (`-m x`, `-mx`), or an optional one that
# can only be attached (`-Skey`).
COMMIT_SHORT_VALUE = "mFcCt"
COMMIT_SHORT_ATTACHED = "Su"
COMMIT_LONG_VALUE = {
    "--message",
    "--file",
    "--reuse-message",
    "--reedit-message",
    "--template",
    "--author",
    "--date",
    "--fixup",
    "--squash",
    "--trailer",
    "--cleanup",
    "--pathspec-from-file",
}
# The verbs that take `--no-verify`. On any other (`log -S`, `grep -e`) the
# word is what is being looked for.
NO_VERIFY_VERBS = {"commit", "push", "merge", "pull", "rebase", "am"}
HOOKS_KEY = "core.hookspath"  # git config keys are case-insensitive
HOOKS_ENV = re.compile(
    r"GIT_CONFIG_(KEY_\d+=core\.hookspath$|PARAMETERS=.*core\.hookspath)", re.I
)


def git_call(words):
    """(global `-c` settings, verb, args) when `words` run git, else None."""
    words = launched(words)
    if not words or Path(words[0]).name not in ("git", "git.exe"):
        return None
    settings, i = [], 1
    while i < len(words) and words[i].startswith("-"):
        w = words[i]
        if w in ("-c", "--config-env"):
            settings += words[i + 1 : i + 2]
            i += 1
        elif w.startswith("--config-env="):
            settings.append(w.partition("=")[2])
        elif w in GIT_GLOBAL_TAKES_VALUE:
            i += 1
        i += 1
    if i >= len(words):
        return None
    return settings, words[i], words[i + 1 :]


def skips_hooks(verb, args):
    """The word of `args` that turns the hooks off: `--no-verify`, or any
    abbreviation git takes for it, and `-n` on `commit` (on `push` it is a dry
    run)."""
    if verb not in NO_VERIFY_VERBS:
        return None
    is_value = False  # the word is the previous option's argument
    for w in args:
        if is_value:
            is_value = False
        elif w == "--":
            return None
        elif len(w) >= len("--no-veri") and "--no-verify".startswith(w):
            return w
        elif verb != "commit":
            is_value = w in ("-m", "-o", "--message", "--push-option")
        elif w in COMMIT_LONG_VALUE:
            is_value = True
        elif re.match(r"-[^-]", w):
            for i, c in enumerate(w[1:], 1):
                if c == "n":
                    return w
                if c in COMMIT_SHORT_VALUE:  # the rest of the word, else the next
                    is_value = i == len(w) - 1
                    break
                if c in COMMIT_SHORT_ATTACHED:
                    break
    return None


def alias_bypass(setting, value, depth):
    """What the git alias `setting` = `value` would skip, or None."""
    if not setting.lower().startswith("alias.") or depth >= MAX_DEPTH:
        return None
    script = value[1:] if value.startswith("!") else f"git {value}"
    return hook_bypass(script, depth + 1)


def config_write(args):
    """(key, value) when `git config <args>` sets a value, else None."""
    words = args[1:] if args[:1] == ["set"] else args
    if args[:1] in (["get"], ["unset"]) or any(
        a.startswith(("--get", "--unset")) for a in words
    ):
        return None
    plain = [a for a in words if not a.startswith("-")]
    return (plain[0], plain[1]) if len(plain) > 1 else None


def hook_bypass(command, depth=0):
    """What in `command` skips the git hooks, or None."""
    runs_hooks, override, shell_stdin = False, None, False
    for words, _, stdin, _ in scan_commands(strip_heredocs(command)):
        rest = launched(words)
        name = Path(rest[0]).name if rest else ""
        shell_stdin = shell_stdin or (stdin and name in SHELLS)
        if name == "eval" and depth < MAX_DEPTH:
            found = hook_bypass(" ".join(rest[1:]), depth + 1)
            if found:
                return found
        override = override or next((w for w in words if HOOKS_ENV.match(w)), None)
        call = git_call(words)
        if not call:
            continue
        settings, verb, args = call
        keys = [c.partition("=")[0].lower() for c in settings]
        for setting in settings:
            key, _, value = setting.partition("=")
            found = alias_bypass(key, value, depth)
            if found:
                return found
        flag = skips_hooks(verb, args)
        if flag:
            return f"git {verb} {flag}"
        if verb in ("commit", "push"):
            runs_hooks = True
            if HOOKS_KEY in keys:
                return f"a {HOOKS_KEY} override on git {verb}"
        write = config_write(args) if verb == "config" else None
        if write:
            if write[0].lower() == HOOKS_KEY:
                return "a git config write of core.hooksPath"
            found = alias_bypass(*write, depth)
            if found:
                return found
    if runs_hooks and override:
        return f"a {HOOKS_KEY} override in the environment"
    # A heredoc fed to a shell is commands, not data.
    body = command.partition("\n")[2]
    if shell_stdin and body and depth < MAX_DEPTH:
        return hook_bypass(body, depth + 1)
    return None


# ---- main ----


def main():
    if sys.argv[1:] == ["--c-scripts"]:
        # stdout: "<id>\0<flags>\0<shell>\0<text>\0" per record.
        for record in script_records(sys.stdin.read()):
            sys.stdout.write("".join(f"{field}\0" for field in record))
        return 0
    if sys.argv[1:] == ["--starts-job-run"]:
        # Exit 0 when the command is already under job-run, else 3.
        return 0 if starts_job_run(sys.stdin.read()) else 3
    if sys.argv[1:] == ["--git-hook-bypass"]:
        # Exit 3, naming it on stdout, when the command skips the git hooks;
        # 0 when it does not. Anything else is a failed scan to the caller.
        found = hook_bypass(sys.stdin.read())
        if found:
            print(found)
            return 3
        return 0
    try:
        data = json.load(sys.stdin)
        if data.get("tool_name") != "Bash":
            return 0
        command = (data.get("tool_input") or {}).get("command")
        if not isinstance(command, str):
            raise TypeError("tool_input.command is missing or not a string")
        expanded = []
        scan = strip_heredocs(command, expanded)
        # The heredoc body of `python3 - <<EOF` is the code guard 2 must read,
        # so it scans the raw command, but only when a Python command runs.
        path = reads_after_truncate(command) if runs_python(scan) else None
        if path is not None:
            print(
                f"BLOCKED: '{command[:200]}' opens {path} for writing and reads it "
                "in the same statement. The write-mode open truncates the file "
                "before the read runs, so the file ends up empty. Read into a "
                "variable first, then write: `s = open(p).read()` then "
                "`open(p, 'w').write(f(s))`.",
                file=sys.stderr,
            )
            return 2
        why = bare_rg(scan)
        if why:
            print(
                f"BLOCKED: '{command[:200]}' runs rg with no path: {why}. rg would "
                "read the harness's stdin and hang until its timeout. Pass a path "
                "(`rg <pattern> .`) or use `git grep <pattern>`.",
                file=sys.stderr,
            )
            return 2
        if replaces_settings_link(scan):
            print(
                f"BLOCKED: '{command[:200]}' replaces ~/.claude/settings.json, "
                "which is meant to be a symlink to "
                "~/.agents/skills/flow/claude/settings.json: a plain file put "
                "there detaches the live config from the repo. Edit it in place "
                "instead: the Edit tool on the file, `cp` or a redirect "
                "(both write through the link), or `sed -i --follow-symlinks`.",
                file=sys.stderr,
            )
            return 2
        lister = full_match_kill(command)
        if lister:
            what = "pkill -f" if lister == "pkill" else "pgrep -f and kill"
            print(
                f"BLOCKED: '{command[:200]}' runs {what}: -f matches the "
                "shell running this call (its command line holds the pattern), "
                "so the kill takes it out. List first, in its own Bash call: `ps -eo "
                "pid,args --no-headers | grep '[p]attern'`. Then `kill <pid>` "
                "in another.",
                file=sys.stderr,
            )
            return 2
        ticks = backtick_bodies(scan) if "`" in scan else []
        ticks += re.findall(r"(?<!\\)`([^`]*)`", "\n".join(expanded))
        if ticks:
            print(
                f"BLOCKED: '{command[:200]}' uses a backtick command substitution. "
                "Claude Code's built-in safety check cannot parse it and refuses "
                "the whole call as a possible dangerous rm, even when nothing is "
                "removed. Write each `cmd` as $(cmd), for example "
                f"`{ticks[0][:80]}` -> $({ticks[0][:80]}).",
                file=sys.stderr,
            )
            return 2
        return 0
    except Exception as e:  # the guard's own fault is reported, never silent
        print(
            json.dumps(
                {
                    "systemMessage": f"block-footguns.py: guard did not run: {type(e).__name__}: {e}"
                }
            )
        )
        return 0


if __name__ == "__main__":
    sys.exit(main())
