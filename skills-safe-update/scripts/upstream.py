#!/usr/bin/env python3
"""Shared upstream-tree lookups for safe-update.sh and skills-status.sh.

Owns: reading `.skill-lock.json` + `.extra-skills.json` into one item list,
the two `gh api` calls that resolve a repo's head commit and tree map, and a
per-repo cache so a repo's tree is fetched at most once per invocation.

Root-tree quirk: `gh api repos/<repo>/git/trees/<sha>?recursive=1` never
lists the repo root itself (needed for a skill living at the repo's top
level, dir==""), and the *response's own* `.sha` field is the commit sha,
not a tree sha, so it can't fill the gap either. The root entry is seeded
instead from `commits/HEAD`'s `.commit.tree.sha`, fetched in the same call
that gets the head commit sha.

Subcommands: `status` (skills-status.sh's report), `prelock` (safe-update.sh's
pre-update hash dump), `sync-extras` (safe-update.sh's hand-installed-skill
sync).

One skill synced on a ticket branch (`safe-update.sh sync`) must not move the
live lock until the branch lands, so `record` writes the new hash to a tracked
`.skill-sync.json` ({name: {"replaces": [hashes], "treeSha": hash}}) and
`apply-synced` moves the lock from it in the primary checkout. A recorded hash
counts only while the lock still holds a hash it replaces. Extras need no
record: their manifest is tracked. `sync-plan` checks a sync before it starts.

Tests: `upstream_test.py`, `sync_test.py`.
"""

import argparse
import base64
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path


def _default_gh_runner(*args):
    return subprocess.run(("gh", *args), capture_output=True)


# Every `gh api` call in this module goes through this one indirection, so
# tests can swap in canned responses instead of touching the network.
_gh_runner = _default_gh_runner


def set_gh_runner(fn):
    global _gh_runner
    prev = _gh_runner
    _gh_runner = fn
    return prev


def gh(*args):
    return _gh_runner(*args)


SYNCED = ".skill-sync.json"


def read_synced(path):
    """The synced-hash record, or {} when there is none. A malformed one raises:
    read as empty it would pass for "nothing was synced"."""
    if path and Path(path).exists():
        return json.loads(Path(path).read_text())
    return {}


def effective_hash(name, locked, synced):
    """The hash `name` is installed from: the recorded one while the lock still
    holds a hash the record replaces, else the lock's own."""
    entry = synced.get(name)
    return entry["treeSha"] if entry and locked in entry["replaces"] else locked


def load_items(lock_path, extras_path, synced_path=None):
    """Read the lockfile and .extra-skills.json into one unified item list.

    Each item: {"name", "owner", "repo", "dir", "hash", "tag"}. `owner`/`repo`
    are None when a lock entry's sourceUrl isn't a recognizable github URL.
    Lock items come first, then extras, each tagged " [extra]".
    """
    items = []
    synced = read_synced(synced_path)
    if lock_path and Path(lock_path).exists():
        lock = json.loads(Path(lock_path).read_text()).get("skills", {})
        for name, e in lock.items():
            m = re.search(r"github\.com[:/]+([^/]+)/([^/.]+)", e.get("sourceUrl", ""))
            skill_dir = re.sub(r"/SKILL\.md$", "", e.get("skillPath", ""))
            owner, repo = m.groups() if m else (None, None)
            items.append(
                {
                    "name": name,
                    "owner": owner,
                    "repo": repo,
                    "dir": skill_dir,
                    "hash": effective_hash(name, e.get("skillFolderHash", ""), synced),
                    "tag": "",
                }
            )
    if extras_path and Path(extras_path).exists():
        extras = json.loads(Path(extras_path).read_text())
        for name, e in extras.items():
            owner, repo = e["repo"].split("/", 1)
            items.append(
                {
                    "name": name,
                    "owner": owner,
                    "repo": repo,
                    "dir": e.get("path", ""),
                    "hash": e.get("treeSha", ""),
                    "tag": " [extra]",
                }
            )
    return items


def prelock_lines(lock_path, extras_path):
    """name<TAB>installed-upstream-hash for every item, lock then extras."""
    return [f"{it['name']}\t{it['hash']}" for it in load_items(lock_path, extras_path)]


def commit_head(owner, repo):
    """Return (head sha, root tree sha) for a repo's default branch, or None."""
    r = gh(
        "api", f"repos/{owner}/{repo}/commits/HEAD", "--jq", '.sha+" "+.commit.tree.sha'
    )
    if r.returncode != 0:
        return None
    head, root_tree = r.stdout.decode().split()
    return head, root_tree


def upstream_tree(owner, repo, cache):
    """{"head": sha, "tree": {"<dir-in-repo>": tree-sha, ...}} or None on failure.

    `cache` is a dict the caller keeps across calls so a repo already looked
    up this invocation isn't fetched twice.
    """
    key = (owner, repo)
    if key in cache:
        return cache[key]
    ch = commit_head(owner, repo)
    if ch is None:
        cache[key] = None
        return None
    head, root_tree = ch
    tree = {"": root_tree}
    # The root entry never needs the recursive trees call (the old inline
    # code skipped it for root-path extras); a failed trees call only makes
    # the non-root dirs unknown, so it is recorded rather than fatal.
    r = gh("api", f"repos/{owner}/{repo}/git/trees/{head}?recursive=1")
    trees_failed = r.returncode != 0
    if not trees_failed:
        for t in json.loads(r.stdout).get("tree", []):
            if t["type"] == "tree":
                tree[t["path"]] = t["sha"]
    result = {"head": head, "tree": tree, "trees_failed": trees_failed}
    cache[key] = result
    return result


def upstream_dir(t, path):
    """(known, sha) for `path` in an `upstream_tree` result: the root ("")
    is always known; other dirs are unknown when the trees call failed."""
    if path == "":
        return True, t["tree"][""]
    if t["trees_failed"]:
        return False, None
    return True, t["tree"].get(path)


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
    r = gh("api", f"repos/{owner}/{repo}/git/trees/{sha}?recursive=1")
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
    present = subprocess.run(
        ["git", "cat-file", "-e", f"{sha}^{{tree}}"], capture_output=True
    )
    if present.returncode != 0:
        listing = tree_listing(owner, repo, sha)
        if listing is None:
            raise RuntimeError(f"cannot read tree {sha} from {owner}/{repo}")
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "GIT_INDEX_FILE": os.path.join(tmp, "index")}
            for path, (mode, oid) in listing.items():
                if mode != "160000":
                    r = gh("api", f"repos/{owner}/{repo}/git/blobs/{oid}")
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
    for it in load_items(lock_path, extras_path, synced_path):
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
        return
    synced = read_synced(synced_path)
    old = synced.get(name, {"replaces": [], "treeSha": None})
    replaces = [*old["replaces"], old["treeSha"], item["hash"]]
    replaces = list(dict.fromkeys(h for h in replaces if h and h != sha))
    if not replaces:
        return
    synced[name] = {"replaces": replaces, "treeSha": sha}
    Path(synced_path).write_text(json.dumps(synced, indent=2, sort_keys=True) + "\n")


def apply_synced(lock_path, synced_path):
    """Move the live lock to every recorded hash that replaces what it holds.
    Returns one report line per skill moved."""
    synced = read_synced(synced_path)
    if not synced or not Path(lock_path).exists():
        return []
    text = Path(lock_path).read_text()
    lock = json.loads(text)
    out = []
    for name, e in lock.get("skills", {}).items():
        have = e.get("skillFolderHash", "")
        want = effective_hash(name, have, synced)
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
    return out


def sync_plan(name, lock_path, extras_path, synced_path):
    """(installed-from hash, current upstream hash) for one skill, both fetched
    into git. Raises RuntimeError when either cannot be had."""
    item = _find(name, lock_path, extras_path, synced_path)
    t = upstream_tree(item["owner"], item["repo"], {})
    known, up = (False, None) if t is None else upstream_dir(t, item["dir"])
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
    for it in load_items(lock_path, extras_path, synced_path):
        name = it["name"]
        if it["tag"] or not it["owner"]:
            continue
        r = subprocess.run(
            ["git", "rev-parse", f"{base}:{name}"], capture_output=True, text=True
        )
        if r.returncode != 0 or r.stdout.strip() == it["hash"]:
            continue
        t = upstream_tree(it["owner"], it["repo"], cache)
        known, up = (False, None) if t is None else upstream_dir(t, it["dir"])
        if not up or up == it["hash"]:
            continue  # status_rows already says UNKNOWN, ORPHAN or on latest
        trees = [
            tree_listing(it["owner"], it["repo"], sha)
            for sha in (r.stdout.strip(), it["hash"], up)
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
        if synced_files:
            out.append(
                f"WARNING: {name}: lock hash is behind the content; already at "
                f"upstream: {', '.join(synced_files)}. Record it on a branch: "
                f"safe-update.sh record {name} {up}"
            )
    return out


def status_rows(base, lock_path, extras_path, synced_path=None, cache=None):
    """[(status, display-name), ...] sorted the way skills-status.sh prints them."""
    items = load_items(lock_path, extras_path, synced_path)
    cache = {} if cache is None else cache
    rows = []
    for it in items:
        r = subprocess.run(
            ["git", "rev-parse", f"{base}:{it['name']}"], capture_output=True, text=True
        )
        local = r.stdout.strip() if r.returncode == 0 else "MISSING"
        if local == "MISSING" and not os.path.lexists(it["name"]):
            # Gone from the tree and from the disk: its own state, never
            # "edited". The update would reinstall it, and safe-update.sh
            # removes it again. A folder on disk the base does not hold (a
            # fresh install, or a base that could not be read) is not this.
            status = "DELETED locally (update keeps it deleted)"
        elif not it["owner"]:
            status = "non-github source (skip)"
        else:
            t = upstream_tree(it["owner"], it["repo"], cache)
            known, upstream = (False, None) if t is None else upstream_dir(t, it["dir"])
            if not known:
                status = "upstream UNKNOWN (gh fetch failed)"
            else:
                folder_hash = it["hash"]
                edited = local != folder_hash
                if upstream is None:
                    status = "ORPHAN (removed upstream)"
                elif edited and folder_hash != upstream:
                    status = "EDITED+STALE (merge needed)"
                elif edited:
                    status = "edited, on latest"
                elif folder_hash != upstream:
                    status = "OUT OF DATE"
                else:
                    status = "clean"
        rows.append((status, it["name"] + it["tag"]))
    order = {"clean": 9, "non-github source (skip)": 8}
    rows.sort(key=lambda r: (order.get(r[0], 0), r[0], r[1]))
    return rows


def sync_extras(extras_path):
    """Sync every hand-installed skill in .extra-skills.json from its github
    upstream; rewrites the manifest's treeSha for whatever it updates.
    Returns the report lines (mirrors the old inline script's prints)."""
    manifest = json.loads(Path(extras_path).read_text())
    cache = {}
    out = []
    for name, e in manifest.items():
        owner, repo = e["repo"].split("/", 1)
        path = e.get("path", "")
        t = upstream_tree(owner, repo, cache)
        known, up = (False, None) if t is None else upstream_dir(t, path)
        if not known:
            out.append(f"  {name}: upstream fetch failed, skipped")
            continue
        if not up:
            out.append(f"  {name}: path {path!r} gone upstream (ORPHAN), skipped")
            continue
        if up == e.get("treeSha"):
            continue
        r = gh("api", f"repos/{owner}/{repo}/tarball/{t['head']}")
        if r.returncode != 0:
            out.append(f"  {name}: tarball fetch failed, skipped")
            continue
        with tarfile.open(fileobj=io.BytesIO(r.stdout), mode="r:gz") as tf:
            prefix = tf.getmembers()[0].name.split("/")[0]
            want = f"{prefix}/{path}".rstrip("/") + "/"
            if Path(name).is_dir():
                shutil.rmtree(
                    name
                )  # reversible: caller's git buffer holds the old version
            for mem in tf.getmembers():
                if (
                    not mem.isfile()
                    or not mem.name.startswith(want)
                    or ".." in mem.name
                ):
                    continue
                dest = Path(name) / mem.name[len(want) :]
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("wb") as f:
                    f.write(tf.extractfile(mem).read())
        e["treeSha"] = up
        out.append(f"  {name}: synced from {repo}@{t['head'][:9]}")
    with Path(extras_path).open("w") as f:
        json.dump(manifest, f, indent=2)
        f.write("\n")
    return out


def build_parser():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd")

    sp = sub.add_parser("status", help="print skills-status.sh's report")
    sp.add_argument(
        "--base", required=True, help="git rev/tree to read local skill hashes from"
    )
    sp.add_argument("--lock", required=True, help="path to .skill-lock.json")
    sp.add_argument("--extras", default=".extra-skills.json")
    sp.add_argument("--synced", default=SYNCED)

    sp = sub.add_parser("prelock", help="dump name<TAB>hash for every tracked skill")
    sp.add_argument("--lock", required=True)
    sp.add_argument("--extras", default=".extra-skills.json")

    sp = sub.add_parser(
        "sync-extras", help="sync hand-installed skills from their upstreams"
    )
    sp.add_argument("--extras", required=True)

    sp = sub.add_parser("apply-synced", help="move the live lock to synced hashes")
    sp.add_argument("--lock", required=True)
    sp.add_argument("--synced", default=SYNCED)

    for name, text in (
        ("record", "record a skill's new upstream hash on a branch"),
        ("sync-plan", "print a skill's installed and upstream hashes"),
    ):
        sp = sub.add_parser(name, help=text)
        sp.add_argument("name")
        if name == "record":
            sp.add_argument("sha")
        sp.add_argument("--lock", required=True)
        sp.add_argument("--extras", default=".extra-skills.json")
        sp.add_argument("--synced", default=SYNCED)

    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.cmd == "status":
        cache = {}
        paths = (args.base, args.lock, args.extras, args.synced)
        for status, name in status_rows(*paths, cache):
            print(f"{name:<32}{status}")
        for line in stale_lock_warnings(*paths, cache):
            print(line)
    elif args.cmd == "prelock":
        for line in prelock_lines(args.lock, args.extras):
            print(line)
    elif args.cmd == "sync-extras":
        for line in sync_extras(args.extras):
            print(line)
    elif args.cmd in ("apply-synced", "record", "sync-plan"):
        try:
            if args.cmd == "apply-synced":
                for line in apply_synced(args.lock, args.synced):
                    print(line)
            elif args.cmd == "record":
                record(args.name, args.sha, args.lock, args.extras, args.synced)
            else:
                print(
                    "\t".join(
                        sync_plan(args.name, args.lock, args.extras, args.synced)
                    )
                )
        except RuntimeError as err:
            print(err, file=sys.stderr)
            return 1
    else:
        build_parser().print_help()
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
