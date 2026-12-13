"""A test's copy of one audit with nothing installed beside it."""
# test-only: the audit suites'

import shutil
from pathlib import Path

_SKILLS = Path(__file__).resolve().parent.parent.parent
_SHARED = ("all-audits/harness/auditlib.py", "common/shellcmd.py")


def copy_audit(root, script):
    """Copy `script` (a skills-root-relative audit module) and the shared
    modules it imports under `root`, and return the copy's path. The copy's
    skills root has no `.venv` and no `node_modules`."""
    for rel in (script, *_SHARED):
        (Path(root) / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(_SKILLS / rel, Path(root) / rel)
    return str(Path(root) / script)
