"""The subagent workers the run files hold: a subagent is no `claude` process
and no herdr pane, so the run files are the only place the box can read one.
`agents.py` adds the count to the box's agent count."""

import runfile


def unsettled_subagents(root=None):
    """How many unsettled subagent clumps the run files under the cache root
    hold (`runfile.run_files`). A settled clump (landed or closed) does not
    count. A run file that cannot be read raises `RunFileError`, never zero:
    an unmeasured box is not an empty one."""
    live = 0
    for file, run, error in runfile.run_files(root):
        if error is not None:
            raise runfile.RunFileError(
                f"could not read the run file {file}, so the subagent "
                f"workers cannot be counted: {error}"
            ) from error
        live += sum(
            1
            for entry in run["clumps"]
            if entry["kind"] == runfile.SUBAGENT and not runfile.settled(entry)
        )
    return live
