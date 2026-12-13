"""Tests for upstream.py's one-skill sync (synced.py): the synced-hash record, moving the
live lock from it, fetching an upstream tree into git, and the stale-lock
warning. A local git repo stands in for github (fake_gh.py). No network."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import fake_gh
import synced
import upstream

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "common"))
import fixture_identity


@pytest.fixture(autouse=True)
def isolated_git(tmp_path, monkeypatch):
    for k in [k for k in os.environ if k.startswith("GIT_")]:
        monkeypatch.delenv(k)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for k, v in fixture_identity.env().items():
        monkeypatch.setenv(k, v)


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def commit(repo, files):
    for path, text in files.items():
        p = Path(repo) / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "x")


class World:
    """An upstream repo with skills/foo at an old and a new version, and a
    local skills repo holding the old version. `old`/`new` are tree shas."""

    def __init__(self, tmp_path):
        self.up, self.local = tmp_path / "up", tmp_path / "local"
        for d in (self.up, self.local):
            d.mkdir()
            git(d, "init", "-q")
        v1 = {"SKILL.md": "one\n", "a.md": "a1\n", "b.md": "b1\n"}
        commit(self.up, {f"skills/foo/{k}": v for k, v in v1.items()})
        self.old = git(self.up, "rev-parse", "HEAD:skills/foo")
        (self.up / "skills/foo/run.sh").write_text("#!/bin/sh\n")
        (self.up / "skills/foo/run.sh").chmod(0o755)
        (self.up / "skills/foo/link").symlink_to("a.md")
        commit(self.up, {"skills/foo/a.md": "a2\n", "skills/foo/b.md": "b2\n"})
        self.new = git(self.up, "rev-parse", "HEAD:skills/foo")
        commit(self.local, {f"foo/{k}": v for k, v in v1.items()})
        self.lock = tmp_path / "lock.json"
        self.synced = tmp_path / "synced.json"
        self.extras = tmp_path / "extras.json"
        self.set_lock(self.old)

    def set_lock(self, sha):
        self.lock.write_text(
            json.dumps(
                {
                    "version": 3,
                    "skills": {
                        "foo": {
                            "sourceUrl": "https://github.com/acme/repo",
                            "skillPath": "skills/foo/SKILL.md",
                            "skillFolderHash": sha,
                        }
                    },
                },
                indent=2,
            )
        )

    def lock_hash(self):
        return json.loads(self.lock.read_text())["skills"]["foo"]["skillFolderHash"]

    def paths(self):
        return str(self.lock), str(self.extras), str(self.synced)


@pytest.fixture
def world(tmp_path, monkeypatch):
    w = World(tmp_path)
    monkeypatch.chdir(w.local)
    prev = upstream.set_gh_runner(lambda *a: fake_gh.answer(w.up, *a))
    yield w
    upstream.set_gh_runner(prev)


def test_fetch_tree_writes_the_exact_tree_and_keeps_it_from_gc(world):
    synced.fetch_tree("acme", "repo", world.new)
    git(world.local, "gc", "-q", "--prune=now")
    listing = git(world.local, "ls-tree", "-r", world.new)
    assert "100755" in listing and "120000" in listing


def test_fetch_tree_refuses_a_tree_upstream_does_not_serve(world):
    with pytest.raises(RuntimeError, match="0000000000"):
        synced.fetch_tree("acme", "repo", "0" * 40)


def test_fetch_tree_refuses_a_rebuild_that_differs_from_the_asked_sha(world):
    def short(*args):
        r = fake_gh.answer(world.up, *args)
        if "/git/trees/" in args[1]:
            body = json.loads(r.stdout)
            body["tree"] = body["tree"][:-1]
            r.stdout = json.dumps(body).encode()
        return r

    upstream.set_gh_runner(short)
    with pytest.raises(RuntimeError, match="rebuilt as"):
        synced.fetch_tree("acme", "repo", world.new)


@pytest.mark.parametrize("kind", ["abbreviated", "commit", "ref"])
def test_record_refuses_anything_but_a_full_tree_sha(world, kind):
    sha = {
        "abbreviated": world.old[:7],
        "commit": git(world.local, "rev-parse", "HEAD"),
        "ref": "HEAD",
    }[kind]
    with pytest.raises(RuntimeError, match="tree"):
        synced.record("foo", sha, *world.paths())
    assert not world.synced.exists()


def test_a_landed_record_does_not_fire_again_after_a_revert(world):
    synced.record("foo", world.new, *world.paths())
    synced.apply_synced(str(world.lock), str(world.synced))
    world.set_lock(world.old)
    assert synced.apply_synced(str(world.lock), str(world.synced)) == []
    assert world.lock_hash() == world.old


def test_record_leaves_the_live_lock_and_names_the_hash_it_replaces(world):
    synced.record("foo", world.new, *world.paths())
    assert world.lock_hash() == world.old
    assert json.loads(world.synced.read_text()) == {
        "foo": {"replaces": [world.old], "treeSha": world.new}
    }


def test_record_twice_before_the_lock_moves_keeps_both_old_hashes(world):
    synced.record("foo", world.new, *world.paths())
    third = git(world.up, "rev-parse", "HEAD^{tree}")
    synced.record("foo", third, *world.paths())
    entry = json.loads(world.synced.read_text())["foo"]
    assert entry == {"replaces": [world.old, world.new], "treeSha": third}


def test_record_for_an_extra_updates_its_treesha(world):
    world.extras.write_text(
        json.dumps({"bar": {"repo": "acme/repo", "path": "skills/foo", "treeSha": "x"}})
    )
    synced.record("bar", world.new, *world.paths())
    assert json.loads(world.extras.read_text())["bar"]["treeSha"] == world.new
    assert not world.synced.exists()


def test_record_refuses_an_untracked_skill(world):
    with pytest.raises(RuntimeError, match="nope"):
        synced.record("nope", world.new, *world.paths())


def test_load_items_serves_the_recorded_hash_over_a_replaced_one(world):
    synced.record("foo", world.new, *world.paths())
    [item] = upstream.load_items(str(world.lock), None, str(world.synced))
    assert item["hash"] == world.new


def test_load_items_ignores_a_record_once_the_lock_has_moved_past_it(world):
    synced.record("foo", world.new, *world.paths())
    world.set_lock("f" * 40)
    [item] = upstream.load_items(str(world.lock), None, str(world.synced))
    assert item["hash"] == "f" * 40


def test_apply_synced_moves_the_lock_and_fetches_the_new_base(world):
    synced.record("foo", world.new, *world.paths())
    git(world.local, "update-ref", "-d", f"refs/skill-bases/{world.new}")
    git(world.local, "gc", "-q", "--prune=now")
    out = synced.apply_synced(str(world.lock), str(world.synced))
    assert world.lock_hash() == world.new
    assert len(out) == 1 and "foo" in out[0]
    assert git(world.local, "cat-file", "-t", world.new) == "tree"
    assert synced.apply_synced(str(world.lock), str(world.synced)) == []


def test_apply_synced_leaves_a_lock_hash_the_record_does_not_replace(world):
    synced.record("foo", world.new, *world.paths())
    world.set_lock("f" * 40)
    assert synced.apply_synced(str(world.lock), str(world.synced)) == []
    assert world.lock_hash() == "f" * 40


def test_malformed_record_is_an_error_not_an_empty_one(world):
    world.synced.write_text("{")
    with pytest.raises(json.JSONDecodeError):
        synced.apply_synced(str(world.lock), str(world.synced))


# --- stale-lock warning ----------------------------------------------------


def warnings(world):
    return synced.stale_lock_warnings("HEAD", *world.paths(), {})


def test_warns_when_changed_files_already_match_upstream(world):
    commit(world.local, {"foo/a.md": "a2\n", "foo/SKILL.md": "one\nlocal\n"})
    [line] = warnings(world)
    assert "foo" in line and "upstream: a.md." in line
    assert "SKILL.md" not in line
    # b.md is still behind: recording upstream would hide that, so merge
    assert "Not at upstream: b.md, link, run.sh." in line
    assert "safe-update.sh sync foo" in line and "record" not in line


def test_warning_says_record_once_nothing_upstream_changed_is_behind(world):
    git(world.local, "rm", "-rqf", "foo")
    synced.fetch_tree("acme", "repo", world.new)
    git(world.local, "read-tree", "--prefix=foo/", "-u", world.new)
    commit(world.local, {"foo/SKILL.md": "one\nlocal\n"})
    [line] = warnings(world)
    assert f"safe-update.sh record foo {world.new}" in line


def test_no_warning_for_a_plain_local_edit(world):
    commit(world.local, {"foo/a.md": "mine\n"})
    assert warnings(world) == []


def test_no_warning_once_the_sync_is_recorded(world):
    commit(world.local, {"foo/a.md": "a2\n"})
    synced.record("foo", world.new, *world.paths())
    assert warnings(world) == []


def test_unreadable_base_is_reported_not_passed(world):
    commit(world.local, {"foo/a.md": "a2\n"})
    world.set_lock("0" * 40)
    [line] = warnings(world)
    assert "not checked" in line and "foo" in line


def test_status_command_prints_the_warning(world, capsys):
    commit(world.local, {"foo/a.md": "a2\n"})
    lock, extras, record = world.paths()
    assert not synced.main(
        [
            "warnings",
            "--base",
            "HEAD",
            "--lock",
            lock,
            "--extras",
            extras,
            "--synced",
            record,
        ]
    )
    assert "WARNING: foo" in capsys.readouterr().out
