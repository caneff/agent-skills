# all.sh: repo-wide (reads every tracked *.py)
"""No file reads through `tracker` a name it does not define (#2878): the names
both adapters share are `tracker_core`'s and `MemoryTracker` is
`tracker_memory`'s. The split gate judges this only on the change that splits."""

from pathlib import Path

import check_split
from tracked_scan import in_fixtures, tracked

ROOT = Path(__file__).resolve().parent.parent
TRACKER = "common/tracker.py"


def test_every_name_read_through_tracker_is_defined_there():
    own = check_split.defined(check_split.parse(ROOT / TRACKER))
    readers, leaks = 0, []
    for path in map(bytes.decode, tracked(ROOT, "*.py")):
        if path == TRACKER or in_fixtures(path):
            continue
        tree = check_split.parse(ROOT / path)
        read = check_split.names_from(path, tree, TRACKER)
        readers += bool(read)
        leaks += [f"{path}: {n}" for n in read if n not in own and n[:2] != "__"]
    assert readers, "no file reads tracker: the scan is broken"
    assert not leaks, "read through tracker, defined elsewhere:\n" + "\n".join(leaks)
