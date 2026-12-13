"""Setup and helpers shared by the sweep driver's test files."""

import contextlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent / "harness"))
os.environ.setdefault("AUDITS_NO_OPEN", "1")
# A test that lifts AUDITS_NO_OPEN must never reach the real Chrome.
os.environ["AUDITS_CHROME"] = "/nonexistent/chrome"
os.environ.setdefault("AUDITS_NO_SYNTH", "1")
import fixture_identity
import procs
import stored_sweeps
import sweep

sys.path.insert(0, str(Path(Path(__file__).absolute().parent, "../common")))


@pytest.fixture(autouse=True)
def _sandboxed_home(tmp_path_factory, monkeypatch):
    """#1815: no test reads or writes the machine's stored sweeps or run
    folders. `HOME` and both XDG roots point at a tmp dir for every test, so a
    `main(argv)` that routes wrongly into a real sweep prunes and writes there,
    and a child process inherits the same sandbox through `os.environ`."""
    home = str(tmp_path_factory.mktemp("home"))
    monkeypatch.setenv("HOME", home)
    monkeypatch.setenv("XDG_DATA_HOME", str(Path(home, "data")))
    monkeypatch.setenv("XDG_CACHE_HOME", str(Path(home, "cache")))
    assert stored_sweeps.stored_sweeps_base().startswith(home), "sandbox failed"
    return home


DRIVER = Path(__file__).absolute().parent / "driver.py"


def _run_driver(*args):
    return subprocess.run(
        [sys.executable, str(DRIVER), *args],
        capture_output=True,
        text=True,
        env={**os.environ, "AUDITS_NO_OPEN": "1", "AUDITS_NO_SYNTH": "1"},
    )


def _index_repo(out):
    """A fixture repo for `index`, beside `out`: the mode's default repo is
    the cwd, this checkout, which a recomputing mutant would read whole."""
    repo = str(Path(out).absolute()).rstrip("/") + "-repo"
    Path(repo).mkdir(parents=True, exist_ok=True)
    return repo


def _run_index(out):
    return _run_driver("index", _index_repo(out), "--out", out)


def _mkdirs(base, *names):
    """Create `names` as directories under `base` and return their paths."""
    paths = [str(base / name) for name in names]
    for path in paths:
        Path(path).mkdir()
    return paths


def _sweep_with_fake_claude(tmp, cache_dir, bin_dir, only, extra_args=(), **extra_env):
    here = str(Path(__file__).absolute().parent)
    for name, fixture in (
        ("claude", "fake_claude_fixture.sh"),
        ("gh", "fake_gh_fixture.sh"),
    ):
        if not os.path.lexists(
            str(Path(bin_dir, name))
        ):  # a second run reuses the same bin_dir
            Path(bin_dir, name).symlink_to(str(Path(here, fixture)))
    # The ceiling variable is dropped from the ambient env so a shell that
    # already exports it cannot make the driver's own setting look unneeded.
    ambient = {
        k: v
        for k, v in os.environ.items()
        if k not in ("CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS", "SWEEP_JOBS")
    }
    env = {
        **ambient,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "XDG_CACHE_HOME": cache_dir,
        # Never the machine's stored sweeps or its real `gh`: the sweep prunes
        # closed records.
        "XDG_DATA_HOME": str(Path(tmp, "data")),
        "AUDITS_NO_OPEN": "1",
        "AUDITS_NO_SYNTH": "1",
        **extra_env,
    }
    return subprocess.run(
        [
            sys.executable,
            str(DRIVER),
            "sweep",
            tmp,
            "--only",
            only,
            *extra_args,
            "--out",
            str(Path(tmp, "out")),
        ],
        capture_output=True,
        text=True,
        env=env,
    )


@contextlib.contextmanager
def _leaked_git_env(victim):
    """Run the body with GIT_DIR/GIT_WORK_TREE pointing at `victim`, the way a
    caller's shell (or a git hook) leaks them into the driver."""
    saved = {k: os.environ.get(k) for k in procs.GIT_REDIRECT_VARS}
    os.environ["GIT_DIR"] = str(Path(victim, ".git"))
    os.environ["GIT_WORK_TREE"] = victim
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _init_git_repo(path):
    # A caller's leaked GIT_DIR/GIT_WORK_TREE would redirect these calls at
    # that repo instead of `path` — scrub them from the child env.
    env = procs.scrubbed_env()
    subprocess.run(["git", "-C", path, "init", "-q"], check=True, env=env)
    fixture_identity.configure(path, tempfile.gettempdir(), env=env)
    Path(path, "a.py").write_text("x = 1\n")
    subprocess.run(["git", "-C", path, "add", "."], check=True, env=env)
    subprocess.run(
        ["git", "-C", path, "commit", "-q", "-m", "init"], check=True, env=env
    )


def _fake_tools_env(tmp, **extra_env):
    """An env whose PATH has the fake `claude` and a succeeding `uv`; `tmp`
    holds both the cache and the fake binaries."""
    here = str(Path(__file__).absolute().parent)
    if not os.path.lexists(str(Path(tmp, "claude"))):
        Path(tmp, "claude").symlink_to(str(Path(here, "fake_claude_fixture.sh")))
        with Path(tmp, "uv").open("w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        Path(tmp, "uv").chmod(0o755)
    # The ceiling is dropped from the ambient env, as in `_sweep_with_fake_claude`.
    ambient = {
        k: v
        for k, v in os.environ.items()
        if k != "CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS"
    }
    return {
        **ambient,
        "PATH": f"{tmp}:{os.environ['PATH']}",
        "XDG_CACHE_HOME": tmp,
        "AUDITS_NO_OPEN": "1",
        "AUDITS_NO_SYNTH": "1",
        **extra_env,
    }


def _mutation_with_fake_claude(repo, tmp, out, **extra_env):
    """Mutation mode over `solver.py` with the fake `claude` and a `uv` that
    succeeds, so the module reaches its audit. `tmp` holds both the cache and
    the fake binaries."""
    str(Path(__file__).absolute().parent)
    return subprocess.run(
        [
            sys.executable,
            str(DRIVER),
            "mutation",
            repo,
            "--modules",
            "solver.py",
            "--out",
            out,
        ],
        capture_output=True,
        text=True,
        env=_fake_tools_env(tmp, **extra_env),
    )


def _repo_with_env_manifest(path):
    _init_git_repo(path)
    Path(path, "pyproject.toml").write_text("[project]\nname = 'x'\n")
    env = procs.scrubbed_env()
    subprocess.run(["git", "-C", path, "add", "."], check=True, env=env)
    subprocess.run(
        ["git", "-C", path, "commit", "-q", "-m", "env"], check=True, env=env
    )


def _seed_run_dir(tmp, worktrees=False):
    run = sweep.RunDir(
        root=tmp,
        logs=str(Path(tmp, "logs")),
        collection=str(Path(tmp, "collection")),
        manifests=str(Path(tmp, "manifests")),
        worktrees=str(Path(tmp, "worktrees")) if worktrees else "",
    )
    for d in (run.logs, run.collection, run.manifests, run.worktrees):
        if d:
            Path(d).mkdir(parents=True, exist_ok=True)
    return run


def _commit_all(repo, msg):
    env = procs.scrubbed_env()
    subprocess.run(["git", "-C", repo, "add", "."], check=True, env=env)
    subprocess.run(["git", "-C", repo, "commit", "-q", "-m", msg], check=True, env=env)


def _mutation_repo(path, modules):
    _init_git_repo(path)
    Path(path, "pyproject.toml").write_text("[project]\nname = 'x'\n")
    for m in modules:
        Path(path, m).write_text("x = 1\n")
        Path(path, f"test_{m}").write_text("def test_x(): pass\n")
    _commit_all(path, "mods")


def _mutation_no_modules(repo, tmp, **extra_env):
    """`mutation` with neither `--modules` nor `--all` over a repo, fake claude and uv on PATH."""
    str(Path(__file__).absolute().parent)
    return subprocess.run(
        [
            sys.executable,
            str(DRIVER),
            "mutation",
            repo,
            "--out",
            str(Path(tmp, "out")),
        ],
        capture_output=True,
        text=True,
        env=_fake_tools_env(tmp, **extra_env),
    )


def _fake_openers(tmp):
    """Opener stubs in `tmp` (first on the fake-tools PATH): a Chrome named by
    `AUDITS_CHROME`, a `wslpath` that answers the path unchanged, and
    `xdg-open`/`open`. Each appends the page it was given to `opened.txt`.
    Returns (that path, the env to merge in)."""
    opened = str(Path(tmp, "opened.txt"))
    stubs = {
        "xdg-open": f'echo "$1" >> {opened}',
        "open": f'echo "$1" >> {opened}',
        "chrome": f'echo "$2" >> {opened}',
        "wslpath": 'echo "$2"',
    }
    for name, body in stubs.items():
        with Path(tmp, name).open("w") as f:
            f.write(f"#!/bin/sh\n{body}\n")
        Path(tmp, name).chmod(0o755)
    return opened, {"AUDITS_NO_OPEN": "0", "AUDITS_CHROME": str(Path(tmp, "chrome"))}


def _pages_opened(opened):
    return Path(opened).read_text().split() if Path(opened).exists() else []


def _multi_fixture(tmp, names):
    """Local clones named `names`, each with a bare `origin` holding `main`;
    returns (repo paths, env with the fake claude and fake gh on PATH)."""
    here = str(Path(__file__).absolute().parent)
    bindir = str(Path(tmp, "bin"))
    Path(bindir).mkdir(parents=True)
    Path(bindir, "claude").symlink_to(str(Path(here, "fake_claude_fixture.sh")))
    Path(bindir, "gh").symlink_to(str(Path(here, "fake_gh_fixture.sh")))
    genv = procs.scrubbed_env()
    repos = []
    for name in names:
        bare, repo = str(Path(tmp, "bare-" + name)), str(Path(tmp, name))
        subprocess.run(
            ["git", "init", "-q", "--bare", "-b", "main", bare], check=True, env=genv
        )
        Path(repo).mkdir()
        _init_git_repo(repo)
        subprocess.run(
            ["git", "-C", repo, "branch", "-M", "main"], check=True, env=genv
        )
        subprocess.run(
            ["git", "-C", repo, "remote", "add", "origin", bare], check=True, env=genv
        )
        subprocess.run(
            ["git", "-C", repo, "push", "-q", "origin", "main"], check=True, env=genv
        )
        subprocess.run(  # a real clone records origin/HEAD; `remote add` does not
            ["git", "-C", repo, "remote", "set-head", "origin", "main"],
            check=True,
            env=genv,
        )
        repos.append(repo)
    ambient = {
        k: v
        for k, v in os.environ.items()
        if k not in ("CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS", "SWEEP_JOBS")
    }
    env = {
        **ambient,
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "XDG_CACHE_HOME": str(Path(tmp, "cache")),
        "XDG_DATA_HOME": str(Path(tmp, "data")),
        "AUDITS_NO_OPEN": "1",
        "AUDITS_NO_SYNTH": "1",
        "FAKE_GH_LOG": str(Path(tmp, "gh.log")),
        "FAKE_CLAUDE_STARTS": str(Path(tmp, "starts.log")),
    }
    return repos, env


def _multi(repos, env, *args, **extra_env):
    return subprocess.run(
        [
            sys.executable,
            str(DRIVER),
            "multi",
            *repos,
            "--only",
            "dead-code",
            *args,
        ],
        capture_output=True,
        text=True,
        env={**env, **extra_env},
    )


def _git_out(repo, *args):
    return subprocess.run(
        ["git", "-C", repo, *args],
        capture_output=True,
        text=True,
        env=procs.scrubbed_env(),
    ).stdout.strip()


def _finding(n, **over):
    row = {
        "bucket": "cut",
        "file": f"src/mod{n}.py",
        "line": 10 + n,
        "category": "unused",
        "summary": f"unused helper number {n}",
        "failure": f"nothing calls helper{n}",
        "after": f"delete helper{n}",
    }
    return {**row, **over}


def _findings_file(tmp, rows, name="findings.jsonl"):
    path = str(Path(tmp, name))
    with Path(path).open("w") as f:
        for row in rows:
            f.write((row if isinstance(row, str) else json.dumps(row)) + "\n")
    return path


def _record_env(tmp, rows, **extra):
    return {
        "FAKE_CLAUDE_FINDINGS_FILE": _findings_file(tmp, rows),
        "FAKE_GH_BODIES": str(Path(tmp, "bodies.log")),
        "AUDITS_NO_SYNTH": "1",
        **extra,
    }


def _gh_calls(env, verb):
    lines = [
        l.split("\t", 1)[1] for l in Path(env["FAKE_GH_LOG"]).read_text().splitlines()
    ]
    return [l for l in lines if l.startswith(verb)]


def _bodies(env):
    path = str(Path(Path(env["FAKE_GH_LOG"]).parent, "bodies.log"))
    return Path(path).read_text() if Path(path).exists() else ""


def _stored(tmp, repo_name, sweep, issue):
    d = str(Path(tmp, "data", "all-audits", repo_name, sweep))
    Path(d, "collection").mkdir(parents=True)
    Path(d, "audit-record.json").write_text(
        json.dumps(
            {
                "issue": issue,
                "url": f"https://github.com/caneff/{repo_name}/issues/{issue}",
                "repo": repo_name,
            }
        )
    )
    os.utime(d, (0, 0))  # far older than 3 days: age must not decide
    return d


def _single(repo, env, **extra):
    return subprocess.run(
        [
            sys.executable,
            str(DRIVER),
            "sweep",
            repo,
            "--only",
            "dead-code",
        ],
        capture_output=True,
        text=True,
        env={**env, **extra},
    )


@pytest.fixture
def _unreadable_dir(tmp_path):
    """A directory chmod 000: `Path.exists()` and `is_dir()` on anything inside
    it raise PermissionError, where `os.path` answered False."""
    if os.geteuid() == 0:
        pytest.skip("root ignores chmod 000")
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0)
    try:
        yield locked
    finally:
        locked.chmod(0o700)


def _swept_with_record(tmp, url="https://github.com/caneff/alpha/issues/42"):
    (a,), env = _multi_fixture(tmp, ["alpha"])
    r = _multi([a], env, **_record_env(tmp, [_finding(1)], FAKE_GH_ISSUE_URL=url))
    assert r.returncode == 0, r.stdout + r.stderr
    return env


def _load(env, *args):
    return subprocess.run(
        [
            sys.executable,
            str(DRIVER),
            "load",
            *args,
        ],
        capture_output=True,
        text=True,
        env=env,
    )


def _stored_sweeps(tmp, name):
    root = str(Path(tmp, "data", "all-audits", name))
    return sorted(str(p) for p in Path(root).iterdir()) if Path(root).is_dir() else []


# --- the multi-repo index (#1721) -- ------------------------------------------


def _multi_page_dirs(tmp):
    base = str(Path(tmp, "data", "all-audits", "multi"))
    return (
        [str(Path(base, d)) for d in sorted(p.name for p in Path(base).iterdir())]
        if Path(base).is_dir()
        else []
    )


def _page_rows(page_html):
    """{repo: (status, row html)} from the page's `<tr data-repo=..>` rows, in order."""
    rows = re.findall(
        r'<tr data-repo="([^"]+)" data-status="([^"]+)">(.*?)</tr>', page_html, re.S
    )
    return {repo: (status, body) for repo, status, body in rows}


def _git_init_tracking(path, *files):
    """`git init` `path` and track `files` (created empty), uncommitted."""
    env = procs.scrubbed_env()
    subprocess.run(["git", "-C", path, "init", "-q"], check=True, env=env)
    for f in files:
        Path(path, f).write_text("")
    if files:
        subprocess.run(["git", "-C", path, "add", *files], check=True, env=env)
