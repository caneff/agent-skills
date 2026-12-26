"""Whose repo a push, a PR or a merge goes to, for git_guard.py: the `gh`
lookups, the verdict cache and the owned-owners list. Every judge returns 0
owned, 1 not owned (a repo this login cannot see included), 2 not readable
(`S.err` says why). Only OWNED is cached: a stale "no" or a network blip must
never harden into a permanent block; delete the cache dir if a repo changes
hands. An entry is trusted only when it holds its own slug, and a PR-base
verdict lives apart under base/, so a fork's own verdict never clears its
parent as a base."""

import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
_common = HERE.parents[2] / "common" if len(HERE.parents) > 2 else None
try:
    sys.path.insert(0, str(_common))
    import owners
except ImportError:
    owners = None


class State:
    err = ""  # why the last judgement could not be made, or gh's answer
    repo = ""  # the repo judged last, for the block text
    login = ""
    answer = ""


S = State()


def run(args, cwd=None):
    try:
        p = subprocess.run(args, capture_output=True, text=True, cwd=cwd, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, "", str(exc)
    return p.returncode, p.stdout, p.stderr


def git_out(directory, *args):
    """git's stdout in `directory`, None when it fails."""
    rc, out, _ = run(["git", "-C", directory, *args])
    return out.rstrip("\n") if rc == 0 else None


def reset():
    S.err = S.repo = ""


def gh_failed(text):
    S.err = "gh: " + (re.sub(r"\s+$", "", text.replace("\n", " ")) or "no error text")


def ieq(a, b):
    return a.lower() == b.lower()


def cache_dir():
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(
        os.environ.get("HOME", ""), ".cache"
    )
    return Path(base) / "claude-git-guard"


def cache_key(slug):
    # `/` becomes `@`, which GitHub names cannot hold, so `a-b/c` and `a/b-c`
    # never share a key.
    return re.sub(r"[^a-z0-9@._-]", "_", slug.lower().replace("/", "@"))


def cached_owned(slug):
    try:
        first = (cache_dir() / cache_key(slug)).read_text().split("\n")[0]
    except OSError:
        return False
    return ieq(first, slug)


def cache_write(path, text):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n")
    except OSError:
        pass


def github_slug(url):
    """OWNER/NAME of any github URL form, None off github. The block text names
    the slug, never the URL: a URL can carry a token."""
    if "github.com" not in url:
        return None
    s = url.split("github.com", 1)[1]
    s = s[1:] if s[:1] in (":", "/") else s
    return s.removesuffix("/").removesuffix(".git")


def gh_login():
    rc, out, err = run(["gh", "api", "user", "-q", ".login"])
    if rc:
        gh_failed(err)
        return 2
    S.login = out.strip()
    if not S.login:
        S.err = "gh: empty answer"
        return 2
    return 0


def gh_repo(url, jq):
    rc, out, err = run(
        ["gh", "repo", "view", url, "--json", "owner,name,isFork,parent", "-q", jq]
    )
    if rc:
        gh_failed(err)
        return (
            1
            if "Could not resolve to a Repository" in S.err or "(HTTP 404)" in S.err
            else 2
        )
    S.answer = out.strip()
    if not S.answer:
        S.err = "gh: empty answer"
        return 2
    return 0


def owner_is_owned(owner):
    """The login's own, or on the list. An unreadable list is 2, the login's own
    repos included."""
    try:
        if owners is None:
            raise OSError("common/owners.py is missing")
        return 0 if owners.is_owned(owner, S.login) else 1
    except (OSError, owners.OwnersError if owners else OSError) as exc:
        S.err = (
            str(exc)
            if "owned-owners" in str(exc)
            else f"the owned-owners list cannot be read ({exc})"
        )
        return 2


def url_is_owned(url):
    """Is the repo at `url` the user's, judged as itself: a fork is its own
    owner's, not its parent's. A URL off github is the user's own experiment."""
    slug = github_slug(url)
    if slug is None:
        return 0
    S.repo = slug
    if cached_owned(slug):
        return 0
    rc = (
        gh_login()
        or gh_repo(url, '.owner.login + "/" + .name')
        or owner_is_owned(S.answer.split("/")[0])
    )
    if rc:
        return rc
    cache_write(cache_dir() / cache_key(slug), slug)
    return 0


def base_is_owned(url):
    """Is the PR base `url` resolves to the user's: its parent when it is a
    fork, else itself. The URL is named to gh explicitly, as a bare `gh repo
    view` would resolve to an `upstream` remote instead."""
    slug = github_slug(url)
    if slug is None:
        return 0
    S.repo = slug
    mapping = cache_dir() / "base" / cache_key(slug)
    if mapping.is_file():
        return 0
    jq = 'if .isFork then (.parent.owner.login + "/" + .parent.name) else (.owner.login + "/" + .name) end'
    rc = gh_login() or gh_repo(url, jq)
    if rc:
        return rc
    S.repo = S.answer
    if rc := owner_is_owned(S.answer.split("/")[0]):
        return rc
    cache_write(mapping, S.answer)
    return 0


def standalone_fork(directory):
    """A fork the user publishes from, marked by the gh default `base` on
    origin (flow/claude/WORKFLOW.md § Gate 1): judged as itself."""
    return git_out(directory, "config", "--get", "remote.origin.gh-resolved") == "base"


def origin_url(directory):
    return git_out(directory, "remote", "get-url", "origin") or ""


def origin_base_is_owned(directory):
    if git_out(directory, "rev-parse", "--show-toplevel") is None:
        S.err = "not inside a git checkout"
        return 2
    if standalone_fork(directory):
        return url_is_owned(origin_url(directory))
    return base_is_owned(origin_url(directory))


def default_bases_are_owned(directory):
    """Every repo gh could take as a PR's default base in `directory`: each
    github remote as itself and, when it is a fork, its parent, plus a repo `gh
    repo set-default` names. Judging them all blocks whatever gh picks."""
    if git_out(directory, "rev-parse", "--git-dir") is None:
        S.err = "not inside a git checkout"
        return 2
    urls = [
        line.split()[1]
        for line in (git_out(directory, "remote", "-v") or "").splitlines()
        if line.endswith("(fetch)")
    ]
    for line in (
        git_out(directory, "config", "--get-regexp", r"^remote\..*\.gh-resolved$") or ""
    ).splitlines():
        if "/" in line.split()[-1]:
            urls.append("https://github.com/" + line.split()[-1])
    for url in urls:
        if rc := url_is_owned(url) or base_is_owned(url):
            return rc
    return 0


def merge_base_is_owned(directory):
    """(rc, why): the base of a merge naming no repo is gh's default, but a
    standalone fork's own origin. With no origin and no resolved gh default
    nothing says where the merge goes: 3."""
    if git_out(directory, "rev-parse", "--show-toplevel") is not None:
        if not origin_url(directory) and not git_out(
            directory, "config", "--get-regexp", r"^remote\..*\.gh-resolved$"
        ):
            return 3, "no origin remote and no gh default in the checkout"
        if standalone_fork(directory):
            return url_is_owned(origin_url(directory)), ""
    return default_bases_are_owned(directory), ""


def owners_are_owned(names):
    S.repo = f"the repo the command names (owner {','.join(names)})"
    if rc := gh_login():
        return rc
    for name in names:
        if rc := owner_is_owned(name):
            return rc
    return 0
