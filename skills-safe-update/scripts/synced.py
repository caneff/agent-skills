#!/usr/bin/env python3
"""One skill synced on a ticket branch, and the warning for a hand sync.

A sync on a branch must not move the live lock until the branch lands, so
`record` writes the new hash to a tracked `.skill-sync.json`
({name: {"replaces": [hashes], "treeSha": hash}}) and `apply-synced` moves the
lock from it in the primary checkout. A recorded hash counts only while the
lock still holds a hash it replaces, and the run that moves the lock drops the
entry. Extras need no record: their manifest is tracked.

Subcommands: `sync-plan`, `record`, `apply-synced` (safe-update.sh) and
`warnings` (skills-status.sh). Tests: `synced_test.py`.
"""

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import upstream


def tree_listing(owner, repo, sha):
    """{path: (mode, object sha)} of every non-directory under a tree, from the
    local git database when it holds it, else from upstream; None when neither
    can serve it."""
    r = subprocess.run(["git", "ls-tree", "-r", "-z", sha], capture_output=True)
    if r.returncode == 0:
        listing = {}
        for line in r.stdout.split(b"\0"):
            if line:
                meta, path = line.split(b"\t", 1)
                mode, _, oid = meta.decode().split()
                listing[os.fsdecode(path)] = (mode, oid)
        return listing
    r = upstream.gh("api", f"repos/{owner}/{repo}/git/trees/{sha}?recursive=1")
    if r.returncode != 0:
        return None
    body = json.loads(r.stdout)
    if body.get("truncated"):
        return None
    return {
        t["path"]: (t["mode"], t["sha"]) for t in body["tree"] if t["type"] != "tree"
    }


def _git(*args, **kwargs):
    return subprocess.run(["git", *args], capture_output=True, check=True, **kwargs)


def fetch_tree(owner, repo, sha):
    """Make upstream tree `sha` an object of this repo and pin it under
    refs/skill-bases/, so it is a merge base after the branch that fetched it
    is squashed and deleted. Raises RuntimeError when upstream cannot serve it."""
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise RuntimeError(f"{sha!r} is not a full tree sha")
    kind = subprocess.run(["git", "cat-file", "-t", sha], capture_output=True)
    if kind.returncode == 0 and kind.stdout.strip() != b"tree":
        raise RuntimeError(f"{sha} is not a tree")
    if kind.returncode != 0:
        listing = tree_listing(owner, repo, sha)
        if listing is None:
            raise RuntimeError(f"cannot read tree {sha} from {owner}/{repo}")
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "GIT_INDEX_FILE": os.path.join(tmp, "index")}
            for path, (mode, oid) in listing.items():
                if mode != "160000":
                    r = upstream.gh("api", f"repos/{owner}/{repo}/git/blobs/{oid}")
                    if r.returncode != 0:
                        raise RuntimeError(f"cannot read {path} from {owner}/{repo}")
                    data = base64.b64decode(json.loads(r.stdout)["content"])
                    _git("hash-object", "-w", "--stdin", "--no-filters", input=data)
                _git("update-index", "--add", "--cacheinfo", mode, oid, path, env=env)
            built = _git("write-tree", env=env).stdout.decode().strip()
        if built != sha:
            raise RuntimeError(f"tree {sha} from {owner}/{repo} rebuilt as {built}")
    _git("update-ref", f"refs/skill-bases/{sha}", sha)


def _find(name, lock_path, extras_path, synced_path=None):
    for it in upstream.load_items(lock_path, extras_path, synced_path):
        if it["name"] == name and it["owner"]:
            return it
    raise RuntimeError(f"{name} is not tracked from a github source")


def record(name, sha, lock_path, extras_path, synced_path):
    """Record that `name` now holds upstream tree `sha`, without touching the
    live lock."""
    item = _find(name, lock_path, extras_path)
    fetch_tree(item["owner"], item["repo"], sha)
    if item["tag"]:
        manifest = json.loads(Path(extras_path).read_text())
        manifest[name]["treeSha"] = sha
        Path(extras_path).write_text(json.dumps(manifest, indent=2) + "\n")
        return f"{name}: recorded {sha[:9]} in {Path(extras_path).name}"
    synced = upstream.read_synced(synced_path)
    old = synced.get(name, {"replaces": [], "treeSha": None})
    replaces = [*old["replaces"], old["treeSha"], item["hash"]]
    replaces = list(dict.fromkeys(h for h in replaces if h and h != sha))
    if not replaces:
        return f"{name}: the lock already holds {sha[:9]}, nothing to record"
    synced[name] = {"replaces": replaces, "treeSha": sha}
    _write_synced(synced_path, synced)
    return f"{name}: recorded {sha[:9]} in {Path(synced_path).name}"


def _write_synced(path, synced):
    if synced:
        Path(path).write_text(json.dumps(synced, indent=2, sort_keys=True) + "\n")
    else:
        Path(path).unlink()


def apply_synced(lock_path, synced_path):
    """Move the live lock to every recorded hash that replaces what it holds,
    and drop each record the lock has been read against, so it cannot fire
    again if the lock later returns to an old hash. Returns one report line per
    skill moved."""
    synced = upstream.read_synced(synced_path)
    if not synced or not Path(lock_path).exists():
        return []
    text = Path(lock_path).read_text()
    lock = json.loads(text)
    out, read = [], []
    for name, e in lock.get("skills", {}).items():
        if name not in synced:
            continue
        read.append(name)
        have = e.get("skillFolderHash", "")
        want = upstream.effective_hash(name, have, synced)
        if want == have:
            continue
        item = _find(name, lock_path, None)
        fetch_tree(item["owner"], item["repo"], want)
        e["skillFolderHash"] = want
        out.append(f"  {name}: lock moved to the synced tree {want[:9]}")
    if out:
        end = "\n" if text.endswith("\n") else ""
        new = json.dumps(lock, indent=2, ensure_ascii=False) + end
        # replace, not truncate: a write cut short must not leave half a lock
        tmp = Path(f"{lock_path}.tmp")
        tmp.write_text(new)
        tmp.replace(lock_path)
    if read:
        _write_synced(synced_path, {k: v for k, v in synced.items() if k not in read})
    return out


def sync_plan(name, lock_path, extras_path, synced_path):
    """(installed-from hash, current upstream hash) for one skill, both fetched
    into git. Raises RuntimeError when either cannot be had."""
    item = _find(name, lock_path, extras_path, synced_path)
    known, up = upstream.current_upstream(item, {})
    if not known:
        raise RuntimeError(f"{name}: upstream fetch failed")
    if not up:
        raise RuntimeError(f"{name}: gone from upstream (ORPHAN)")
    for sha in (item["hash"], up):
        fetch_tree(item["owner"], item["repo"], sha)
    return item["hash"], up


def stale_lock_warnings(base, lock_path, extras_path, synced_path, cache):
    """One line per lock-tracked skill whose recorded hash is behind its
    content (#2548): a file differing from that base already equals current
    upstream. A skill that cannot be checked says so."""
    out = []
    for it in upstream.load_items(lock_path, extras_path, synced_path):
        name = it["name"]
        if it["tag"] or not it["owner"]:
            continue
        have = upstream.local_hash(base, name)
        if have in ("MISSING", it["hash"]):
            continue
        known, up = upstream.current_upstream(it, cache)
        if not up or up == it["hash"]:
            continue  # status_rows already says UNKNOWN, ORPHAN or on latest
        trees = [
            tree_listing(it["owner"], it["repo"], sha) for sha in (have, it["hash"], up)
        ]
        if None in trees:
            out.append(f"WARNING: {name}: not checked for a stale lock hash")
            continue
        local, old, new = trees
        synced_files = sorted(
            p
            for p in {*local, *old, *new}
            if local.get(p) != old.get(p) and local.get(p) == new.get(p)
        )
        if not synced_files:
            continue
        behind = sorted(
            p for p in {*old, *new} if old.get(p) != new.get(p) != local.get(p)
        )
        if behind:
            # recording `up` here would pass these off as your own edits
            advice = (
                f"Not at upstream: {', '.join(behind)}. Merge on a branch: "
                f"safe-update.sh sync {name}"
            )
        else:
            advice = f"Record it on a branch: safe-update.sh record {name} {up}"
        out.append(
            f"WARNING: {name}: lock hash is behind the content; already at "
            f"upstream: {', '.join(synced_files)}. {advice}"
        )
    return out


def build_parser():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    parsers = {
        "apply-synced": "move the live lock to synced hashes",
        "record": "record a skill's new upstream hash",
        "sync-plan": "a skill's installed and upstream hashes",
        "warnings": "lock hashes behind their content",
    }
    for cmd, text in parsers.items():
        parsers[cmd] = q = sub.add_parser(cmd, help=text)
        q.add_argument("--lock", required=True)
        q.add_argument("--extras", default=".extra-skills.json")
        q.add_argument("--synced", default=upstream.SYNCED)
    for cmd in ("record", "sync-plan"):
        parsers[cmd].add_argument("name")
    parsers["record"].add_argument("sha")
    parsers["warnings"].add_argument("--base", required=True)
    return p


def main(argv=None):
    a = build_parser().parse_args(argv)
    paths = (a.lock, a.extras, a.synced)
    if a.cmd == "apply-synced":
        out = apply_synced(a.lock, a.synced)
    elif a.cmd == "record":
        out = [record(a.name, a.sha, *paths)]
    elif a.cmd == "sync-plan":
        out = ["\t".join(sync_plan(a.name, *paths))]
    else:
        out = stale_lock_warnings(a.base, *paths, {})
    for line in out:
        print(line)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as err:
        sys.exit(str(err))
