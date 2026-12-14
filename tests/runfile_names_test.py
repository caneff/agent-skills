"""Every `runfile.<name>` a tracked `.py`, `.rs` or `.sh` file writes resolves on the
`runfile` module (#2595).

# all.sh: repo-wide (scans every tracked .py, .rs and .sh file)

`runfile.py` re-exports names from the modules it was split into, and a caller in an embedded
Python snippet is one no Python suite imports. The scan is over text, so a comment naming a
`runfile` attribute is held to the same rule. `runfile.py` is the file's name, not an access.
A `from runfile import` is not read.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

from tracked_scan import GIT_ENV, tracked

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "implement-spec"))
import runfile

ACCESS = re.compile(r"\brunfile\.(?!py\b)([A-Za-z_]\w*)")


def accesses(root):
    """`{name: [paths]}` for each `runfile.<name>` in a tracked file under `root`."""
    found = {}
    for raw in tracked(root, "*.py", "*.rs", "*.sh"):
        path = os.fsdecode(raw)
        for name in ACCESS.findall(Path(root, path).read_text()):
            found.setdefault(name, []).append(path)
    return found


def test_every_runfile_name_a_tracked_file_writes_resolves():
    found = accesses(ROOT)
    # The caller this test exists for: a scan that stops reading it finds nothing wrong.
    blockers = "flow/lane/src/bin/implement_dispatch/base/blockers.rs"
    assert blockers in found.get("checked_run_id", []), "the scan missed blockers.rs"
    missing = {
        name: sorted(set(paths))
        for name, paths in found.items()
        if not hasattr(runfile, name)
    }
    assert missing == {}, f"runfile has no such name (name: callers): {missing}"


def test_the_scan_reads_embedded_snippets_and_skips_the_file_name(tmp_path):
    # Split so the scan of the real tree does not read these fixtures as callers.
    mod = "run" + "file"
    files = {
        "a.rs": f'let s = r#"\n{mod}.in_rust(1)\n"#;\n',
        "b.sh": f"python3 -c 'import {mod}; {mod}.in_shell'\n",
        "c.py": f"# see {mod}.py\n{mod}.in_python\n{mod}_testlib.other\n",
        "d.md": f"{mod}.in_markdown\n",
    }
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, env=GIT_ENV, check=True)
    for rel, text in files.items():
        (tmp_path / rel).write_text(text)
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, env=GIT_ENV, check=True)
    assert accesses(tmp_path) == {
        "in_rust": ["a.rs"],
        "in_shell": ["b.sh"],
        "in_python": ["c.py"],
    }
