"""The words behind git_guard.py: every command a Bash call runs, read once with
footgun_tokenize.py, and where each one runs. No rule reads raw command text.

A `Unit` is a text with its commands (`Scan`) and the directory they run in:
`lead` is the one literal leading `cd <absolute path> &&`, `why` says what
else moved git where this guard cannot follow. Text a shell is handed (`bash
-c`, `eval`, a pipe into a shell, a heredoc fed to one, `xargs`, `ssh`...) makes
every word holding blanks read as a script too: that over-reads, so it can only
refuse more."""

import os
import re
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

import git_guard_owner as own
import git_guard_walk as walk
from footgun_hook_bypass import git_call
from footgun_shell import (
    HEREDOC,
    MAX_DEPTH,
    SHELLS,
    launched,
    shell_c_call,
    strip_prefix,
)
from footgun_tokenize import SEPARATORS, commands, tokenize

GIT = ("git", "git.exe")
RUNNERS = {"eval", "xargs", "watch", "parallel", "ssh"}
GITDIR = re.compile(r"GIT_(DIR|WORK_TREE|COMMON_DIR)=|^--(git-dir|work-tree)")
UNLITERAL = re.compile(r"[$`\\]")
# Commands whose `-R` is recursion or the like, never gh's repo flag. A command
# not listed keeps its `-R`, so an unknown one can only over-block.
OTHER_DASH_R = {"chgrp", "chmod", "chown", "cp", "diff", "egrep", "fgrep", "grep", "ls", "rg", "rm"}  # fmt: skip
CD_WHY = "a cd or pushd in the command"


@dataclass
class Cmd:
    words: list
    piped: bool
    stdin: bool
    kind: str  # top; sub (a `$(...)` body); script (text a shell is handed)
    commented: bool  # a `#` comment follows the command on its line


@dataclass
class Git:
    prefix: list  # the words before `git`: `xargs`, `env -C d`, `setsid`
    settings: list  # `-c key=value`
    verb: str
    args: list
    opts: list  # git's own options before the verb
    cmd: Cmd

    def dirs(self):
        return [b for a, b in pairwise(self.opts) if a == "-C"]


def here_strings(tokens):
    """The words fed to a shell by `<<<`, which `commands` leaves out as a
    redirect target."""
    out, cur, fed, take = [], [], [], False
    for kind, tok in [*tokens, ("o", ";")]:
        if kind == "o" and tok in SEPARATORS:
            head = strip_prefix(cur)
            if fed and head and Path(head[0]).name in SHELLS:
                out += fed
            cur, fed = [], []
        elif kind == "o":
            take = take or tok == "<<<"
        elif take:
            fed.append(str(tok))
            take = False
        else:
            cur.append(tok)
    return out


def scan(text, kind="top", depth=0):
    bodies, scripts, out = [], [], []
    tokens = tokenize(text, bodies)
    words = [t for k, t in tokens if k == "w"]
    # Between two words only blanks, operators and comments can stand.
    ends = [w.span[0] for w in words[1:]] + [len(text)] * bool(words)
    marked = {
        id(w)
        for w, end in zip(words, ends, strict=True)
        if "#" in text[w.span[1] : end]
    }
    for ws, piped, stdin in commands(tokens):
        out.append(Cmd(ws, piped, stdin, kind, id(ws[-1]) in marked))
        rest = strip_prefix(ws)
        if rest[:1] == ["eval"] and len(rest) > 1:
            scripts.append(" ".join(rest[1:]))
        if call := shell_c_call(rest):
            scripts.append(call[2])
        if g := git_of(out[-1]):
            # An alias is a git command line, or a shell script after `!`.
            aliases = [
                re.match(r"alias\.[^=]+=(.*)", x, re.I | re.S) for x in g.settings
            ]
            scripts += [
                m[1][1:] if m[1][:1] == "!" else "git " + m[1] for m in aliases if m
            ]
    scripts += here_strings(tokens)
    if depth < MAX_DEPTH:
        for body in bodies:
            out += scan(body, "sub", depth + 1)
        for script in scripts:
            out += scan(script, "script", depth + 1)
    return out


def git_of(cmd):
    """The git call in `cmd`, found at the first word named git, so a wrapper
    this guard does not know (`setsid git push`) hides nothing."""
    w = cmd.words
    for i, word in enumerate(w):
        # `git git` is never a call: the first is an option's value
        # (`sudo -u git git push`, `xargs -I git git push`).
        nxt = Path(w[i + 1]).name if i + 1 < len(w) else ""
        if Path(word).name in GIT and nxt not in GIT:
            call = git_call(w[i:])
            if not call:
                return None
            run = launched(w[i:])
            return Git(
                w[:i],
                call[0],
                call[1],
                call[2],
                run[1 : len(run) - len(call[2]) - 1],
                cmd,
            )
    return None


def gh_of(cmd):
    """(noun, verb, rest) of the `gh <noun> <verb>` call in `cmd`, or None."""
    w = cmd.words
    for i, word in enumerate(w):
        if Path(word).name == "gh":
            rest, got = w[i + 1 :], []
            for _ in range(2):
                n = 0
                while n < len(rest) and rest[n].startswith("-"):
                    n += 2 if rest[n] in ("-R", "--repo") else 1
                got.append(rest[n] if n < len(rest) else "")
                rest = rest[n + 1 :]
            return got[0], got[1], rest
    return None


def is_create(cmd):
    g = gh_of(cmd)
    return bool(g) and g[0] == "pr" and g[1] in ("create", "new")


def is_merge(cmd):
    g = gh_of(cmd)
    if g and g[:2] == ("pr", "merge"):
        return True
    return "--merge" in cmd.words and any(
        Path(w).name == "pr_settle.py" for w in cmd.words
    )


def hands(cmd):
    """Does `cmd` run text it is given as a script?"""
    rest = strip_prefix(cmd.words)
    name = Path(rest[0]).name if rest else ""
    if name in RUNNERS or (name == "tmux" and "send-keys" in rest):
        return True
    if re.fullmatch(r"python3?", name) and "-c" in rest:
        return True
    if name in SHELLS and (cmd.piped or cmd.stdin or shell_c_call(rest)):
        return True
    g = git_of(cmd)
    return bool(g) and (
        any(re.match(r"alias\.[^=]+=!", s, re.I) for s in g.settings)
        or (g.verb == "submodule" and "foreach" in g.args)
        or (g.verb == "rebase" and any(a == "--exec" or a.startswith(("-x", "--exec=")) for a in g.args))
    )  # fmt: skip


def blanks(cmds, depth=0):
    """Each word of `cmds` holding blanks, read as a script."""
    out = [
        c
        for cmd in cmds
        for w in cmd.words
        if re.search(r"\s", w)
        for c in scan(w, "script")
    ]
    return out + blanks(out, depth + 1) if out and depth < MAX_DEPTH else out


def feeds_shell(line):
    return any(
        Path(rest[0]).name in SHELLS | {"eval", "source", "."}
        for c in scan(line)
        if (rest := strip_prefix(c.words))
    )


def split_heredocs(command):
    """(`command` with every heredoc body cut out, the bodies fed to a shell)."""
    out, fed, delim, body, run = [], [], None, [], False
    for line in command.split("\n"):
        if delim is not None:
            if line.strip() == delim:
                delim = None
                if run:
                    fed.append("\n".join(body))
            else:
                body.append(line)
            continue
        out.append(line)
        for m in HEREDOC.finditer(line):
            # An arithmetic `((` still open before the `<<` makes it a shift.
            before = line[: m.start()] + m.group(1)
            if "((" in before and "))" not in before.rsplit("((", 1)[1]:
                continue
            delim, body, run = m.group(3), [], feeds_shell(line)
            break
    if delim is not None and run:  # never closed: bash still runs what was read
        fed.append("\n".join(body))
    return "\n".join(out), fed


class Scan:
    def __init__(self, text, fed=()):
        self.cmds = scan(text)
        for body in fed:
            self.cmds += scan(body, "script")
        self.handed = bool(fed) or any(map(hands, self.cmds))
        if self.handed:
            self.cmds += blanks(self.cmds)


def lead_of(text, cds):
    """(path, why): the one literal leading `cd <absolute path> &&` when the
    text has no other cd, else why that cannot be told ('' for no cd)."""
    if not cds:
        return "", ""
    sts = walk.statements(text)
    first = sts[0] if sts else None
    if not (
        first
        and first.depth == 0
        and first.after == "&&"
        and len(first.words) == 2
        and first.words[0] == "cd"
        and not text[: first.words[0].span[0]].strip()
    ):
        return "", CD_WHY
    word = first.words[1]
    path = str(word)
    if UNLITERAL.search(path):
        return "", CD_WHY
    if path == "~" or path.startswith("~/"):
        if text[word.span[0]] != "~":
            return "", CD_WHY
        home = os.environ.get("HOME", "")
        if not home.startswith("/"):
            return "", "a leading cd ~ with no absolute $HOME"
        path = (home.rstrip("/") + path[1:]) or "/"
    elif not path.startswith("/"):
        return "", CD_WHY
    if ".." in path.split("/"):
        return "", "a '..' in the leading cd path"
    # `cd d && x & git push`: the `&` runs the cd in a subshell, so what follows
    # runs where it did not.
    for i, st in enumerate(sts):
        if st.after in (";", "\n", "&") and st.depth == 0:
            if st.after == "&" and i + 1 < len(sts):
                return "", "a cd beside a background '&'"
            break
    return (path, "") if cds == 1 else ("", CD_WHY)


@dataclass
class Unit:
    text: str
    scan: Scan
    lead: str
    why: str
    gitdir: bool
    cds: int

    @property
    def cmds(self):
        return self.scan.cmds

    @property
    def unsure(self):
        """May the words misread what runs: it is handed to a shell, or holds
        `$'...'`, whose escapes bash reads in ways this tokenizer may not."""
        return self.scan.handed or "$'" in self.text


def unit_of(text, fed=(), lead=None):
    s = Scan(text, fed)
    cds = sum(walk.changes_directory(c.words) for c in s.cmds)
    gitdir = any(GITDIR.search(w) for c in s.cmds for w in c.words)
    if lead is not None:  # placed by the walk, which refused every other cd
        return Unit(text, s, lead, "", gitdir, 0)
    return Unit(text, s, *lead_of(text, cds), gitdir, cds)


def placed(whole):
    """The units whose pushes, removals and creates each run where the walk
    puts them: `whole` when no cd or `$` -C/--repo value needs one, and when the
    walk cannot read the command (its `why` then holds)."""
    w = [x for c in whole.cmds for x in c.words]
    dollar = any(
        a in ("-C", "-R", "--repo") and b.startswith("$") for a, b in pairwise(w)
    )
    if not (dollar or (whole.cds and whole.why)):
        return [whole]
    if whole.scan.handed or whole.gitdir:
        return [whole]
    fields = walk.walk(whole.text)
    if fields[0].startswith("X"):
        return [whole]
    pairs = fields[:-1]
    return [
        unit_of(pairs[i + 1][1:], lead=pairs[i][1:]) for i in range(0, len(pairs), 2)
    ]


def value_owner(v):
    """The owner a repo value names, `?` when it names a repo but no owner,
    None when it is no repo (a path)."""
    parts = v.split("/")
    if m := re.match(r"[A-Za-z][A-Za-z0-9+.-]*://(.*)", v):
        rest = m[1].split("/")
        return rest[1] if len(rest) > 1 and rest[1] else "?"
    if re.match(r"[^/]*@[^/]*:", v):
        owner = parts[0].partition(":")[2]
        return owner if owner and len(parts) == 2 else "?"
    if v[:1] not in ("/", "~", ".") and 2 <= len(parts) <= 3:
        return parts[1] if len(parts) == 3 else parts[0]
    return None


def repo_values(cmds, keep_all=False):
    """Every value `--repo`, `-R` and `GH_REPO=` give in `cmds`: gh takes its
    repo flag on any spelling (`-Ro/r`, `-R=o/r`, `--repo=o/r`)."""
    for c in cmds:
        run = launched(c.words)
        drop = not keep_all and bool(run) and Path(run[0]).name in OTHER_DASH_R
        w = c.words
        for i, x in enumerate(w):
            nxt = w[i + 1] if i + 1 < len(w) else ""
            if x.startswith("GH_REPO="):
                yield x[8:]
            elif x.startswith("--repo="):
                yield x[7:]
            elif x == "--repo" or (x == "-R" and not drop):
                yield nxt
            elif x.startswith("-R") and not x.startswith("--") and not drop:
                yield x[2:].removeprefix("=")


def named_owners(cmds, keep_all=False):
    """Owners the commands name by repo value or PR URL, `?` for a repo with no
    owner (never the user's)."""
    out = [value_owner(v) for v in repo_values(cmds, keep_all)]
    for c in cmds:
        for w in c.words:
            out += re.findall(r"github\.com/([^/\s]+)/[^/\s]+/pull/", w)
    return [o for o in out if o]


class Block(Exception):
    pass


class Unresolved(Exception):
    pass


def shell_expands(s):
    return bool(re.search(r"[$`*?[{]", s)) or s.startswith("~")


# ---- where git runs -------------------------------------------------------


def checkout(directory):
    """(top, linked) of the checkout holding `directory`, None outside one."""
    out = own.git_out(
        directory, "rev-parse", "--show-toplevel", "--absolute-git-dir",
        "--path-format=absolute", "--git-common-dir",
    )  # fmt: skip
    lines = (out or "").split("\n")
    return (lines[0], lines[1] != lines[2]) if len(lines) == 3 else None


def target(g, u):
    """(top, linked) of the checkout the git call `g` runs in: `git -C <path>`
    or the leading cd, resolved with realpath so a `..` or a symlink cannot
    name another checkout. A second -C, a comment or a path that does not
    resolve is refused, not parsed: Unresolved says why."""
    why = u.why or ("a GIT_DIR-style variable or flag" if u.gitdir else "")
    if why:
        raise Unresolved(why)
    if g and g.cmd.commented:
        raise Unresolved("a '#' in the command")
    dirs = g.dirs() if g else []
    if g and g.opts.count("-C") > 1:
        raise Unresolved("more than one -C")
    what = "the leading cd path" if u.lead and not dirs else "a -C path"
    d = dirs[0] if dirs else "."
    if u.lead and not d.startswith("/"):
        d = f"{u.lead}/{d}"
    found = checkout(os.path.realpath(d))
    if not found:
        raise Unresolved(f"{what} that does not resolve to a checkout ('{d}')")
    return found


def in_scratch(top, linked):
    return "/.scratch/" in top and linked
