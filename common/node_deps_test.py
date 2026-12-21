"""Tests for `scratch_run.install_node_deps` in a real git repo with linked worktrees (#3155): when
node_modules is the primary checkout's, when it is the worktree's own, and that nothing done in a
worktree reaches through the link. `npm` is a stub on PATH that logs where it ran and installs
what the lockfile lists; `HOME` and the git config are the test's own."""

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import fixture_identity
import pytest
import scratch_run
import shellcmd

# Like the real one, `npm ci` empties node_modules first, `npm install` replaces only what the lock
# changed (checked against npm 11 on this repo's own lock), and both write npm's record last.
NPM = f"""#!{sys.executable}
import json, os, shutil, sys, time
from pathlib import Path
with open(os.environ["NPM_LOG"], "a") as log:
    log.write(f"{{' '.join(sys.argv[1:])}} in {{os.getcwd()}}\\n")
if sys.argv[1] == "run":
    sys.exit(os.environ.get("PREPARE_RED"))
if os.environ.get("NPM_HOLLOW"):
    sys.exit()
modules = Path("node_modules")
modules.mkdir(exist_ok=True)
for old in modules.iterdir() if sys.argv[1] == "ci" else ():
    shutil.rmtree(old) if old.is_dir() else old.unlink()
packages = json.loads(Path("package-lock.json").read_text()).get("packages", {{}})
held = {{k: v for k, v in packages.items() if k and not v.get("optional")}}
for name in held:
    Path(name).mkdir(parents=True, exist_ok=True)
    Path(name, "package.json").write_text("{{}}")
if os.environ.get("NPM_PID"):
    Path(os.environ["NPM_PID"]).write_text(str(os.getpid()))
time.sleep(float(os.environ.get("NPM_SLOW", 0)))
(modules / ".package-lock.json").write_text(json.dumps({{"packages": held}}))
"""


def manifests(version="1.0.0", folder="", scripts=None, **extra):
    """The two manifests of a package that depends on `x` at `version`."""
    packages = {
        "": {},
        "node_modules/x": {"version": version},
        "node_modules/other-os": {"version": "1.0.0", "optional": True},
    }
    return {
        f"{folder}package.json": json.dumps({"scripts": scripts or {}}),
        f"{folder}package-lock.json": json.dumps({"packages": packages | extra}),
    }


def git(cwd, *args):
    return shellcmd.git([*fixture_identity.c_args(), *args], cwd=cwd).stdout


def commit(root, files):
    for name, text in files.items():
        Path(root, name).parent.mkdir(parents=True, exist_ok=True)
        Path(root, name).write_text(text)
    git(root, "add", ".")
    git(root, "commit", "-qm", "c")


@pytest.fixture
def primary(tmp_path, monkeypatch):
    """A primary checkout that ignores `node_modules/`, a rule no symlink matches."""
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "npm").write_text(NPM)
    (tmp_path / "bin" / "npm").chmod(0o755)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("NPM_LOG", str(tmp_path / "npm.log"))
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    root = tmp_path / "primary"
    git(tmp_path, "init", "-q", "-b", "main", str(root))
    commit(root, {".gitignore": "node_modules/\n", **manifests()})
    return root


def worktree(primary, name="wt"):
    path = primary.parent / name
    git(primary, "worktree", "add", "-q", "--detach", str(path))
    return path


def npm_calls(primary):
    log = primary.parent / "npm.log"
    text = log.read_text() if log.exists() else ""
    return text.replace(str(primary.parent) + "/", "").splitlines()


def is_shared(primary, tree, folder=""):
    modules = tree / folder / "node_modules"
    return (
        modules.is_symlink() and modules.resolve() == primary / folder / "node_modules"
    )


def test_a_worktree_links_the_primarys_install_which_is_made_once(primary):
    one, two = worktree(primary, "one"), worktree(primary, "two")
    for tree in (one, two, one):
        scratch_run.install_node_deps(tree, 30)
    assert is_shared(primary, one) and is_shared(primary, two)
    assert (one / "node_modules/x/package.json").is_file()
    assert npm_calls(primary) == ["ci in primary"]


def test_a_nested_package_links_the_primarys_copy_of_that_folder(primary):
    commit(primary, manifests("2.0.0", folder="web/"))
    tree = worktree(primary)
    scratch_run.install_node_deps(tree / "web", 30)
    assert is_shared(primary, tree, "web")
    assert npm_calls(primary) == ["ci in primary/web"]


def test_the_link_is_ignored_where_the_repo_ignores_only_a_directory(primary):
    tree = worktree(primary)
    scratch_run.install_node_deps(tree, 30)
    assert git(tree, "status", "--porcelain") == ""


@pytest.mark.parametrize("changed", ["package.json", "package-lock.json"])
def test_a_changed_manifest_gets_its_own_install_and_the_primarys_survives(
    primary, changed
):
    tree = worktree(primary)
    scratch_run.install_node_deps(tree, 30)
    text = manifests("2.0.0", scripts={"new": "true"})[changed]
    (tree / changed).write_text(text)
    scratch_run.install_node_deps(tree, 30)
    assert not (tree / "node_modules").is_symlink()
    assert (primary / "node_modules/x/package.json").is_file()
    assert npm_calls(primary) == ["ci in primary", "ci in wt"]
    scratch_run.install_node_deps(tree, 30)
    assert len(npm_calls(primary)) == 2, "a finished install of its own was run again"
    git(tree, "checkout", "-q", "--", changed)
    if changed == "package-lock.json":
        scratch_run.install_node_deps(tree, 30)
        assert is_shared(primary, tree), "manifests equal again, and still not shared"


@pytest.mark.parametrize(
    "files",
    [
        manifests(**{"node_modules/own": {"link": True, "resolved": "packages/own"}}),
        manifests(scripts={"postinstall": "true"}),
    ],
    ids=["a workspace package", "an install script"],
)
def test_a_package_the_primary_cannot_serve_gets_its_own_install(primary, files):
    commit(primary, files)
    tree = worktree(primary)
    scratch_run.install_node_deps(tree, 30)
    assert not (tree / "node_modules").is_symlink()
    assert npm_calls(primary) == ["ci in wt"]


def stale(name, primary):
    """`primary`'s lock changed after its install, by one field of `x` or by a package added."""
    changed = {
        "version": manifests("2.0.0"),
        "resolved": manifests(
            **{"node_modules/x": {"version": "1.0.0", "resolved": "u"}}
        ),
        "integrity": manifests(
            **{"node_modules/x": {"version": "1.0.0", "integrity": "s"}}
        ),
        "a package": manifests(**{"node_modules/y": {"version": "1.0.0"}}),
    }
    commit(primary, changed[name])


@pytest.mark.parametrize("change", ["version", "resolved", "integrity", "a package"])
def test_a_stale_primary_is_updated_in_place_and_shared(primary, change):
    """Worktrees may be running from it, so what the change does not touch stays put."""
    scratch_run.install_node_deps(primary, 30)
    (primary / "node_modules/untouched").mkdir()
    stale(change, primary)
    one, two = worktree(primary, "one"), worktree(primary, "two")
    for tree in (one, two):
        scratch_run.install_node_deps(tree, 30)
        assert is_shared(primary, tree)
    assert npm_calls(primary) == ["ci in primary", "install --no-save in primary"]
    assert (primary / "node_modules/untouched").is_dir()


@pytest.mark.parametrize(
    "name", ["package-lock.json", "node_modules/.package-lock.json"]
)
def test_a_lock_or_record_that_does_not_parse_is_never_installed(primary, name):
    scratch_run.install_node_deps(primary, 30)
    (primary / name).write_text("<<<<<<< not json")
    if name == "package-lock.json":
        with pytest.raises(scratch_run.ScratchError, match="failed in"):
            scratch_run.install_node_deps(primary, 30)
    else:
        scratch_run.install_node_deps(primary, 30)
    assert len(npm_calls(primary)) == 2


def test_a_git_that_cannot_answer_is_a_failure_not_an_install_of_its_own(primary):
    tree = worktree(primary)
    git(primary, "config", "core.repositoryformatversion", "99")
    with pytest.raises(scratch_run.ScratchError, match="git cannot read"):
        scratch_run.install_node_deps(tree, 30)
    assert npm_calls(primary) == []


def test_a_package_outside_git_is_installed_in_place(primary, tmp_path):
    loose = tmp_path / "loose"
    loose.mkdir()
    for name, text in manifests().items():
        (loose / name).write_text(text)
    scratch_run.install_node_deps(loose, 30)
    assert npm_calls(primary) == ["ci in loose"]


def test_an_installer_that_is_killed_takes_npm_with_it(primary, monkeypatch, tmp_path):
    """Its lock goes with it, so an npm left running would race the next caller's."""
    pid = tmp_path / "npm.pid"
    monkeypatch.setenv("NPM_PID", str(pid))
    monkeypatch.setenv("NPM_SLOW", "20")
    command = [sys.executable, scratch_run.__file__, "install", str(primary), "30"]
    with subprocess.Popen(command) as caller:
        assert wait_for(lambda: pid.exists() and pid.read_text()), "npm never started"
        caller.kill()
    npm = Path("/proc", pid.read_text())
    assert wait_for(lambda: not npm.exists()), "npm outlived its installer"


def wait_for(answer):
    """The first true `answer()` within 10 s, else its last."""
    deadline = time.monotonic() + 10
    while not (got := answer()) and time.monotonic() < deadline:
        time.sleep(0.05)
    return got


def test_prepare_runs_in_the_worktree_and_a_red_one_is_run_again(primary, monkeypatch):
    commit(primary, manifests(scripts={"prepare": "husky"}))
    tree = worktree(primary)
    monkeypatch.setenv("PREPARE_RED", "no husky")
    with pytest.raises(scratch_run.ScratchError, match="`npm run prepare` failed"):
        scratch_run.install_node_deps(tree, 30)
    monkeypatch.delenv("PREPARE_RED")
    scratch_run.install_node_deps(tree, 30)
    scratch_run.install_node_deps(tree, 30)
    assert is_shared(primary, tree)
    assert npm_calls(primary) == ["ci in primary", *["run prepare in wt"] * 2]


@pytest.mark.parametrize("how", ["worktree remove", "scratch run"])
def test_removing_a_worktree_drops_the_link_and_not_what_it_points_to(primary, how):
    if how == "worktree remove":
        tree = worktree(primary)
        scratch_run.install_node_deps(tree, 30)
        assert is_shared(primary, tree)
        git(primary, "worktree", "remove", "--force", str(tree))
        assert not os.path.lexists(tree)
    else:
        log = primary.parent / "run.log"
        scratch_run.run_in_scratch_tree(
            str(primary), "HEAD", "test -L node_modules && pwd", str(log), 30
        )
        assert not os.path.lexists(log.read_text().strip())
    assert (primary / "node_modules/x/package.json").is_file()


def test_npm_ci_never_runs_through_a_link(primary):
    """A primary whose own node_modules is a link: `npm ci` there would empty the target."""
    elsewhere = primary.parent / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "kept").write_text("")
    (primary / "node_modules").symlink_to(elsewhere)
    scratch_run.install_node_deps(primary, 30)
    assert (elsewhere / "kept").is_file()
    assert (primary / "node_modules/x/package.json").is_file()


def test_concurrent_callers_wait_for_one_install(primary, monkeypatch):
    """tests/all.sh starts its node suites at once (#1845, #2011): each must return to a finished
    tree, from the primary and from two worktrees alike."""
    monkeypatch.setenv("NPM_SLOW", "1")
    trees = [primary, *(worktree(primary, n) for n in ("a", "b"))] * 2
    done = "import sys, pathlib; sys.exit(not pathlib.Path(sys.argv[1], 'node_modules/.package-lock.json').is_file())"
    command = '"$0" "$1" install "$2" 30 && "$0" -c "$3" "$2"'
    callers = [
        subprocess.Popen(
            ["sh", "-c", command, sys.executable, scratch_run.__file__, str(t), done]
        )
        for t in trees
    ]
    assert [c.wait(timeout=60) for c in callers] == [0] * len(trees)
    assert npm_calls(primary) == ["ci in primary"]


@pytest.mark.parametrize("lost", ["the package", "the record"])
def test_a_half_installed_tree_is_installed(primary, lost):
    scratch_run.install_node_deps(primary, 30)
    gone = "x/package.json" if lost == "the package" else ".package-lock.json"
    (primary / "node_modules" / gone).unlink()
    scratch_run.install_node_deps(primary, 30)
    assert (primary / "node_modules" / gone).is_file()
    assert len(npm_calls(primary)) == 2


def test_a_version_1_lock_is_installed_once_by_npms_record_alone(primary):
    commit(primary, {"package-lock.json": '{"lockfileVersion": 1}'})
    for _ in range(2):
        scratch_run.install_node_deps(primary, 30)
    assert npm_calls(primary) == ["ci in primary"]
    (primary / "node_modules/.package-lock.json").unlink()
    scratch_run.install_node_deps(primary, 30)
    assert npm_calls(primary) == ["ci in primary"] * 2


def test_an_npm_that_installs_nothing_and_exits_0_is_a_failure(primary, monkeypatch):
    monkeypatch.setenv("NPM_HOLLOW", "1")
    with pytest.raises(scratch_run.ScratchError, match="exited 0 but"):
        scratch_run.install_node_deps(worktree(primary), 30)


def test_every_test_audit_suite_that_runs_node_installs_first():
    suites = sorted((Path(__file__).parents[1] / "test-audit").glob("*.test.sh"))
    node = [
        s
        for s in suites
        if re.search(r"(^|[^\w.-])node( |$)|audit\.mjs", s.read_text(), re.M)
    ]
    assert len(node) >= 4, node
    call = "python3 ../common/scratch_run.py install . 900"
    assert [s.name for s in node if call not in s.read_text().splitlines()] == []
