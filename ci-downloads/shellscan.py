"""The shell half of ci-downloads' checker: read a script's commands and name
the ones that download a tool."""

import re
from pathlib import Path

SHELLS = {"sh", "bash", "zsh", "dash"}
# Commands that run what a substitution handed them (`bash -c "$(curl …)"`).
EVALUATORS = SHELLS | {"eval", "source"}
# Put in the word that holds a `$(…)` or `<(…)` which runs curl.
CURL_INSIDE = "\0curl"
KEYWORDS = {
    "if", "then", "else", "elif", "do", "while", "until", "!", "{",
    "time", "exec", "command", "nohup", "builtin",
}  # fmt: skip
# Programs whose argument list, first in an array literal of a test file, may
# download (argvscan.py).
ARGV_PROGRAMS = {
    "uv", "uvx", "npx", "bunx", "npm", "pnpm", "yarn", "pip", "pip3", "wget",
    "playwright", "go", "cargo",
}  # fmt: skip
RUNNERS = {"uv", "poetry", "pdm", "pipenv", "pnpm", "yarn"}
VALUE_FLAGS = {
    "-u", "-g", "--with", "--python", "-p", "--project", "--group",
    "--extra", "--directory",
}  # fmt: skip
TIMEOUT_FLAGS = {"-s", "-k", "--signal", "--kill-after"}
NPM_VALUE_FLAGS = {
    "--prefix", "-C", "--workspace", "-w", "--cache", "--loglevel",
    "--registry", "--omit", "--include",
}  # fmt: skip
# Which findings apply where. A local gate keeps these: its `setup` recipe may
# well install a browser or a binary once, which a CI step must not do on every
# run. A CI step has every finding but `uvx` and `npm ci`, which starts from
# nothing there.
LOCAL_ONLY_FINDINGS = {"uvx-fetch", "npm-ci", "uv-run-with"}
LOCAL_FINDINGS = LOCAL_ONLY_FINDINGS | {
    "npx-fetch", "pip-install", "curl-pipe-shell",
}  # fmt: skip
# `npm ci` and `npm install-ci-test` by npm's own aliases.
NPM_CI = {
    "ci", "clean-install", "ic", "install-clean", "isntall-clean",
    "install-ci-test", "cit", "clean-install-test", "sit",
}  # fmt: skip
UVX_VALUE_FLAGS = {
    "--with", "--with-editable", "--with-requirements", "-p", "--python",
    "--index", "--index-url", "--default-index", "--extra-index-url",
    "--directory", "--project", "--env-file", "-c", "--constraints",
}  # fmt: skip


def pipelines(script):
    """The commands of a shell script, grouped by pipeline:
    `[[(words, line offset), ...], ...]`. Quoted text stays one word, so a
    command named inside a string is not a command; comments, arithmetic and
    heredoc bodies are dropped; a `$(...)` or `<(...)` is read, quoted or not,
    since it runs."""
    found = []
    _scan(script, 0, 0, False, found)
    return found


class Quoted(str):
    """A word that is one whole quoted string (`echo "a b"`, `X="a b"`; not
    `echo "a"b`), with the line offset it starts on and the string itself,
    which is the word less an assignment's `X=`."""


class _Level:
    """The command being read at one nesting level of a script."""

    def __init__(self, found, line):
        self.found, self.start = found, line
        self.pipeline, self.words, self.word = [], [], None
        self.word_line = line
        # How the word read so far is quoted: None (not at all), "open" (inside
        # its one quoted piece), "closed" (that piece ended it), "mixed".
        self.shape = None
        self.prefix = 0  # the length of a `X=` the quoted piece follows

    def add(self, text, line, quoted=False):
        if self.word is None:
            if not self.words:
                self.start = line
            self.word, self.word_line = "", line
        if not quoted and self.shape == "closed":
            self.shape = "mixed"
        self.word += text

    def begin_quote(self):
        assigned = re.fullmatch(r"[A-Za-z_]\w*\+?=", self.word or "")
        self.shape = "open" if self.word is None or assigned else "mixed"
        self.prefix = len(self.word) if assigned else 0

    def end_quote(self):
        if self.shape == "open":
            self.shape = "closed"

    def end_word(self):
        if self.word is not None:
            word = self.word
            if self.shape == "closed":
                word = Quoted(word)
                word.line, word.string = self.word_line, word[self.prefix :]
            self.words.append(word)
            self.word, self.shape, self.prefix = None, None, 0

    def end_command(self):
        self.end_word()
        if self.words:
            self.pipeline.append((self.words, self.start))
            self.words = []

    def end_pipeline(self):
        self.end_command()
        if self.pipeline:
            self.found.append(self.pipeline)
            self.pipeline = []


def _arithmetic_end(s, i):
    """The index after the `))` closing the `((` or `$((` at `s[i]`, or None
    when it is not arithmetic."""
    start = s.index("((", i)
    depth = 0
    for k in range(start, len(s)):
        depth += (s[k] == "(") - (s[k] == ")")
        if depth == 0:
            return k + 1 if s[k - 1] == ")" else None
    return None


def _expansion(s, i, line, level):
    """Read the arithmetic or substitution starting at `s[i]` into the current
    word; `(i, line)` after it, or None when neither starts there."""
    if s.startswith("$((", i):
        end = _arithmetic_end(s, i)
        if end:
            level.add("0", line)
            return end, line + s.count("\n", i, end)
    if not s.startswith(("$(", "<("), i):
        return None
    level.add("", line)
    first = len(level.found)
    i, line = _scan(s, i + 2, line, True, level.found)
    if any(command(w)[0] == "curl" for p in level.found[first:] for w, _ in p):
        level.add(CURL_INSIDE, line)
    return i, line


def _double_quoted(s, i, line, level):
    """Read the string whose opening quote is before `s[i]`."""
    level.begin_quote()
    level.add("", line, quoted=True)
    while i < len(s) and s[i] != '"':
        expanded = s.startswith("$(", i) and _expansion(s, i, line, level)
        if expanded:
            i, line = expanded
            level.shape = "mixed"  # what it expands to is not in the text
            continue
        if s[i] == "\\":
            i += 1
        line += s[i : i + 1] == "\n"
        level.add(s[i : i + 1], line, quoted=True)
        i += 1
    level.end_quote()
    return i + 1, line


def _heredoc_bodies(s, i, line, heredocs):
    """Skip the bodies that start at `s[i]`, one per pending terminator."""
    while heredocs and i < len(s):
        end = s.find("\n", i)
        end = len(s) if end < 0 else end
        if s[i:end].strip() == heredocs[0]:
            heredocs.pop(0)
        line += 1
        i = end + 1
    return i, line


def _operator(s, i, level):
    """Read the control operator at `s[i]`; the index after it, or None."""
    if s.startswith(("||", "&&"), i):
        level.end_pipeline()
        return i + 2
    if s[i] == "|":
        level.end_command()
        return i + (2 if s.startswith("|&", i) else 1)
    redirect = s[i] == "&" and (s[i - 1 : i] == ">" or s[i + 1 : i + 2] == ">")
    if s[i] in ";&`" and not redirect:
        level.end_pipeline()
        return i + 1
    return None


def _ansi_quote(s, i):
    """True when the `$` at `s[i]` opens a `$'...'`: a `'` follows and the
    `$`s before it do not pair into `$$` (the pid)."""
    if s[i + 1 : i + 2] != "'":
        return False
    run = 0
    while s[i - run - 1 : i - run] == "$" and i - run > 0:
        run += 1
    return run % 2 == 0


def _ansi_end(s, i):
    """The index of the `'` closing a `$'...'` whose body starts at `s[i]`,
    or len(s) when it never closes."""
    while i < len(s) and s[i] != "'":
        i += 2 if s[i] == "\\" else 1
    return min(i, len(s))


def _scan(s, i, line, in_substitution, found):
    """Scan from `s[i]` on line offset `line`; return `(i, line)` after the
    closing paren of a substitution, or at the end."""
    level = _Level(found, line)
    heredocs = []
    depth = 0
    heredoc = re.compile(r"<<-?[ \t]*\\?(['\"]?)([\w.-]+)\1")
    while i < len(s):
        c = s[i]
        if level.word is None and s.startswith("((", i) and _arithmetic_end(s, i):
            end = _arithmetic_end(s, i)
            line += s.count("\n", i, end)
            i = end
        elif expanded := _expansion(s, i, line, level):
            i, line = expanded
        elif c == "\\":
            if s[i + 1 : i + 2] == "\n":
                line += 1
            else:
                level.add(s[i + 1 : i + 2], line)
            i += 2
        elif c == "$" and _ansi_quote(s, i):
            # `$'...'`: a backslash escapes the next character, so `\'` does
            # not close it (as flow/claude/hooks/footgun_tokenize.py reads it).
            end = _ansi_end(s, i + 2)
            level.begin_quote()
            level.add(s[i + 2 : end], line, quoted=True)
            level.end_quote()
            line += s.count("\n", i, end)
            i = end + 1
        elif c == "'":
            end = s.find("'", i + 1)
            end = len(s) if end < 0 else end
            level.begin_quote()
            level.add(s[i + 1 : end], line, quoted=True)
            level.end_quote()
            line += s.count("\n", i, end)
            i = end + 1
        elif c == '"':
            i, line = _double_quoted(s, i + 1, line, level)
        elif c == "#" and level.word is None:
            end = s.find("\n", i)
            i = len(s) if end < 0 else end
        elif s.startswith("<<<", i):
            level.add("<<<", line)
            i += 3
        elif m := heredoc.match(s, i):
            level.end_word()
            heredocs.append(m.group(2))
            i = m.end()
        elif c == "\n":
            empty = not level.words and level.word is None
            if not (empty and s[:i].rstrip().endswith("|")):
                level.end_pipeline()
            i, line = _heredoc_bodies(s, i + 1, line + 1, heredocs)
        elif c in " \t\r":
            level.end_word()
            i += 1
        elif (after := _operator(s, i, level)) is not None:
            i = after
        elif c in "()":
            level.end_pipeline()
            i += 1
            if c == ")" and in_substitution and depth == 0:
                return i, line
            depth += 1 if c == "(" else -1
        else:
            level.add(c, line)
            i += 1
    level.end_pipeline()
    return i, line


def skip_flags(words, valued):
    while words and words[0].startswith("-"):
        flag = words.pop(0)
        if flag in valued and words:
            words.pop(0)


def command(words):
    """`(name, args)` of the program a command runs, with assignments, shell
    keywords and runners (`sudo`, `uv run`, `python -m`) taken off. `bunx`
    and `npm exec` are named `npx`; `pnpm dlx` and `yarn dlx` are `dlx`."""
    words = list(words)
    while words:
        head = Path(words[0]).name
        if re.match(r"[A-Za-z_]\w*\+?=", words[0]) or words[0] in KEYWORDS:
            words.pop(0)
        elif head in ("sudo", "env"):
            words.pop(0)
            skip_flags(words, VALUE_FLAGS)
        elif head == "timeout":
            words.pop(0)
            skip_flags(words, TIMEOUT_FLAGS)
            del words[:1]  # the duration
        elif head in RUNNERS and words[1:2] in (["run"], ["exec"]):
            del words[:2]
            skip_flags(words, VALUE_FLAGS)
        elif (head == "uv" and words[1:2] == ["pip"]) or (
            head in ("pnpm", "yarn") and words[1:2] == ["playwright"]
        ):
            words.pop(0)
        elif re.fullmatch(r"python[\d.]*", head) and words[1:2] == ["-m"]:
            del words[:2]
        elif head == "bunx":
            return "npx", words[1:]
        elif head == "npm" and words[1:2] in (["exec"], ["x"]):
            return "npx", words[2:]
        elif head in ("pnpm", "yarn") and words[1:2] == ["dlx"]:
            return "dlx", words[2:]
        else:
            return head, words[1:]
    return "", []


def leading(words):
    """`(popped, rest)`: the assignments, shell keywords, `sudo` and `env` that
    come before a command's program."""
    words, popped = list(words), []
    while words and (
        re.match(r"[A-Za-z_]\w*\+?=", words[0])
        or words[0] in KEYWORDS
        or Path(words[0]).name in ("sudo", "env")
    ):
        popped.append(words.pop(0))
    return popped, words


def _take_flags(words):
    """Pop the leading flags (and the values of valued ones) off `words`."""
    flags = []
    while words and words[0].startswith("-"):
        flags.append(words.pop(0))
        if flags[-1] in VALUE_FLAGS | UVX_VALUE_FLAGS and words:
            del words[0]
    return flags


def _uv_run_with(words):
    """The finding for `uv run --with <package>` with no `--offline` among uv's
    own flags, or None: it asks the index whenever its cached copy is stale and
    downloads the package when the cache is empty. `command()` drops those
    flags with `uv run`, so it is read from the words."""
    popped, words = leading(words)
    if any(re.fullmatch(r"UV_OFFLINE=(1|true|yes|on)", w) for w in popped):
        return None
    if not words or Path(words[0]).name != "uv":
        return None
    del words[0]
    flags = _take_flags(words)  # before `run`
    if words[:1] != ["run"]:
        return None
    del words[0]
    flags += _take_flags(words)  # before the program
    if "--offline" in flags or not any(f.startswith("--with") for f in flags):
        return None
    return (
        "uv-run-with",
        "`uv run --with <package>` without `--offline` asks the index when its"
        " cache is stale and downloads the package when it is empty",
    )


def _found(words, listed):
    """Every finding of one command: its `uv run --with`, which `command()`
    strips, and the download of the program it then runs."""
    found = [_uv_run_with(words), _download(*command(words), listed)]
    return [f for f in found if f]


def _subcommand(args):
    return next((a for a in args if not a.startswith(("-", "+"))), None)


def _operands(args, valued):
    """`args` without flags, the values of `valued` flags, and redirections."""
    args, kept = list(args), []
    while args:
        arg = args.pop(0)
        if arg.endswith((">", "<")) or arg in valued:
            del args[:1]
        elif not (arg.startswith("-") or ">" in arg or "<" in arg):
            kept.append(arg)
    return kept


def _package(spec):
    """`spec` without its version: `@a/b@1` is `@a/b`."""
    at = spec.find("@", 1)
    return spec if at < 0 else spec[:at]


def _npx(args, listed):
    """The finding for an `npx` call, or None. `listed()` is the names the
    repo's dependencies provide."""
    args = list(args)
    packages, offline = [], False
    while args and args[0].startswith("-"):
        flag = args.pop(0)
        if flag == "--":
            break
        if flag in ("--no-install", "--no", "--offline"):
            offline = True
        elif flag in ("-p", "--package") and args:
            packages.append(args.pop(0))
        elif flag.startswith("--package="):
            packages.append(flag.split("=", 1)[1])
    if not args and not packages:
        return None
    if args and _package(args[0]) == "playwright":
        found = _download("playwright", args[1:], listed)
        if found:
            return found
    if offline:
        return None
    wanted = packages or args[:1]
    missing = [
        p
        for p in map(_package, wanted)
        if not p.startswith((".", "/")) and p not in listed()
    ]
    if not missing:
        return None
    return (
        "npx-fetch",
        f"`npx {missing[0]}`: no package.json dependency here has that name or"
        " bin, so it is fetched on every run",
    )


def _uvx(args):
    """The finding for `uvx <tool>` (`uv tool run` alike), or None."""
    args = list(args)
    while args and args[0].startswith("-"):
        flag = args.pop(0)
        if flag == "--offline":
            return None
        if flag.startswith("--from="):
            args.insert(0, flag.split("=", 1)[1])
        elif flag in UVX_VALUE_FLAGS:
            del args[:1]
    if not args:
        return None
    return "uvx-fetch", f"`uvx {_package(args[0])}` downloads on every run"


def _npm_install(args):
    """The finding for `npm ci`, or for `npm install` of a named package, or
    None: with no package it installs what the lock file pins, and nothing when
    that is there. `npm ci` empties node_modules and starts again."""
    operands = _operands(args, NPM_VALUE_FLAGS)
    if operands[:1] and operands[0] in NPM_CI:
        return (
            "npm-ci",
            f"`npm {operands[0]}` empties node_modules and installs it again; call"
            " `python3 ~/.agents/skills/common/scratch_run.py install <dir>"
            " <seconds>`, which shares the primary checkout's",
        )
    if operands[:1] not in (["install"], ["i"], ["add"]):
        return None
    remote = [p for p in operands[1:] if not p.startswith((".", "/", "~", "file:"))]
    if not remote:
        return None
    return "npm-install", f"`npm install {remote[0]}` downloads on every run"


def _download(name, args, listed):
    """`(category, reason)` when this command downloads a tool, else None."""
    sub = _subcommand(args)
    if _package(name) == "playwright" and sub in ("install", "install-deps"):
        return f"playwright-{sub}", f"`playwright {sub}` downloads on every run"
    if name == "uv":
        rest = list(args)
        skip_flags(rest, VALUE_FLAGS)
        if rest[:2] == ["tool", "run"]:
            name, args = "uvx", rest[2:]
    if name == "uvx":
        return _uvx(args)
    if name == "npx":
        return _npx(args, listed)
    if name == "npm":
        return _npm_install(args)
    if name == "dlx" and sub:
        return "npx-fetch", f"`dlx {sub}` downloads on every run"
    if name == "wget":
        return "wget", "`wget` downloads on every run"
    if re.fullmatch(r"pip[\d.]*", name) and sub == "install":
        return "pip-install", "`pip install` downloads on every run"
    if name in ("go", "cargo") and sub == "install":
        return f"{name}-install", f"`{name} install` downloads on every run"
    return None


def downloads(script, listed):
    """`(line offset, category, reason)` for each download in a script."""
    piped = "curl-pipe-shell", "`curl | sh` downloads and runs on every run"
    for pipeline in pipelines(script):
        fetch = None
        for words, line in pipeline:
            name, args = command(words)
            if name == "curl":
                fetch = line
            elif name in SHELLS and fetch is not None:
                yield fetch, *piped
                fetch = None
            if name in EVALUATORS and any(CURL_INSIDE in a for a in args):
                yield line, *piped
            for found in _found(words, listed):
                yield line, *found


def quoted_commands(script, listed):
    """`(line offset, category, string)` for each quoted string in a script
    whose first word is a download command, the same set `downloads` flags.
    Nothing here knows whether the string runs: it may be a message, a
    fixture, or a command kept as data to run later. A string in a command
    that is itself that download is `downloads`' finding, not repeated."""
    for pipeline in pipelines(script):
        for words, _ in pipeline:
            own = {f[0] for f in _found(words, listed)}
            for word in words:
                if not isinstance(word, Quoted):
                    continue
                for found in _found(word.string.split(), listed):
                    if found[0] not in own:
                        yield word.line, found[0], word.string
