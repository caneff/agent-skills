#!/usr/bin/env python3
"""A fake `gh api` for the sync tests: serves the three endpoints synced.py
reads, from a local git repo named by $FAKE_UPSTREAM or passed to `answer`."""
# test-only: the sync suites' fake gh

import base64
import json
import os
import subprocess
import sys


def answer(upstream_repo, *args):
    """CompletedProcess for one `gh api <path>` call; exit 1 when unknown."""

    def git(*a):
        return subprocess.run(
            ["git", "-C", str(upstream_repo), *a], capture_output=True, check=True
        ).stdout

    path = args[1].split("?")[0].split("/")
    try:
        if path[3:] == ["commits", "HEAD"]:
            out = git("rev-parse", "HEAD", "HEAD^{tree}").split()
            body = b" ".join(out) + b"\n"
        elif path[3:5] == ["git", "trees"]:
            entries = []
            for line in git("ls-tree", "-r", "-t", "-z", path[5]).split(b"\0"):
                if line:
                    meta, name = line.split(b"\t", 1)
                    mode, kind, sha = meta.decode().split()
                    entries.append(
                        {"path": name.decode(), "mode": mode, "type": kind, "sha": sha}
                    )
            body = json.dumps({"truncated": False, "tree": entries}).encode()
        elif path[3:5] == ["git", "blobs"]:
            content = base64.encodebytes(git("cat-file", "blob", path[5])).decode()
            body = json.dumps({"content": content, "encoding": "base64"}).encode()
        else:
            return subprocess.CompletedProcess(args, 1, stdout=b"")
    except subprocess.CalledProcessError:
        return subprocess.CompletedProcess(args, 1, stdout=b"")
    return subprocess.CompletedProcess(args, 0, stdout=body)


if __name__ == "__main__":
    r = answer(os.environ["FAKE_UPSTREAM"], *sys.argv[1:])
    sys.stdout.buffer.write(r.stdout)
    sys.exit(r.returncode)
