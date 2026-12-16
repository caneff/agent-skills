"""The siblings lens's units, per repo, and the listing of their files
(`polish.py siblings`)."""

import subprocess
import sys

# The siblings lens compares units of one repo; this is the one home of which
# units. A repo with no entry has the lens skipped. `read` names what was read
# to decide each set, so a later reader can tell a read set from a guessed one.
# `include` and `exclude` are git glob
# pathspecs: `*` stops at a `/`, `**` crosses.
SIBLINGS = {
    "sudokupad-scripts": {
        "what": "the userscripts",
        "read": "#1968's 2026-11-21 polish run, which profiled the repo's userscripts as siblings",
        "include": ["*.user.js"],
        "exclude": [],
    },
    "penpa-edit": {
        "what": "the solve-UI modules and the CI issue-filing scripts, both fork-owned",
        "read": (
            "#1968's 2026-11-23 read of penpa-edit's .gitattributes merge=ours "
            "paths and the four .github/scripts filers; 2026-12-16: "
            "file-upstream-triage.sh is gone "
            "(penpa-edit #815)"
        ),
        "include": [
            "docs/ui/**",
            "docs/js/*.js",
            ".github/scripts/file-issue-once.sh",
            ".github/scripts/nightly-seam-issue.sh",
            ".github/scripts/ui-corpus-issue.sh",
        ],
        # Upstream grid-type classes: restructuring them fights every upstream merge.
        "exclude": ["docs/js/class_*.js"],
    },
    "twitch-rules-scroller": {
        "what": "the shipped userscripts and the OBS browser-source pages",
        "read": (
            "2026-11-30: git ls-files; both *.user.js headers and bodies "
            "(sudokupad-sync 3697 lines, khinsider-media 79); the four *.stub.user.js "
            "wrappers; caption-page.mjs and chat-page.mjs, which both open "
            "reconnecting-stream.mjs; the head of output.html; AGENTS.md "
            "(the userscript deploy rule). 2026-12-16: git ls-files; the heads "
            "of alert.html, alert-page.mjs, app.js, the three layout/sticker "
            "pages, station-picker.mjs, focus-hand-back.mjs and the four "
            "*-panel.mjs; control.html's module imports"
        ),
        # The stubs are siblings of each other (one header shape each); the
        # page and dock-panel modules are siblings of the html they drive.
        "include": [
            "*.user.js",
            "*.html",
            "layout/**/*.html",
            "*-page.mjs",
            "*-panel.mjs",
            "app.js",
            "station-picker.mjs",
            "focus-hand-back.mjs",
        ],
        "exclude": ["*.e2e.stub.user.js"],
    },
    "sudokumaker-custom-constraints": {
        "what": "the examples: one directory each under examples/, all held to one layout",
        "read": (
            "2026-11-30: git ls-files examples/ (13 example dirs plus _shared); "
            "docs/example-layout.md (required files and the example.toml manifest "
            "that check_layout.py reads); the file lists of house-gac and "
            "numbered-rooms; AGENTS.md"
        ),
        # _shared is the shared-code folder the lens reads for its shape, not a
        # sibling; .golden holds frozen floors and PUZZLE_LINK*/gen_* hold
        # generated boards, none of which is hand-written to compare.
        "include": ["examples/*/**"],
        "exclude": [
            "examples/_shared/**",
            "examples/*/.golden/**",
            "examples/*/**/PUZZLE_LINK*",
            "examples/*/**/gen_*.json",
        ],
    },
}


class SiblingsError(Exception):
    """The listing cannot be given whole; `code` is the exit status."""

    def __init__(self, message, code):
        super().__init__(message)
        self.code = code


def _listed(root, include, exclude):
    """The tracked files under `root` that `include` names and `exclude` does not."""
    specs = [f":(glob){include}"] + [f":(exclude,glob){p}" for p in exclude]
    try:
        out = subprocess.run(
            ["git", "-C", root, "ls-files", "-z", "--", *specs],
            capture_output=True,
            text=True,
        )
    except OSError as e:
        raise SiblingsError(f"git ls-files failed in {root}: {e}", 2) from e
    if out.returncode != 0:
        raise SiblingsError(f"git ls-files failed in {root}: {out.stderr.strip()}", 2)
    return [f for f in out.stdout.split("\0") if f]


def sibling_files(repo, root):
    """The files under `root` that `repo`'s entry names, sorted. An include that
    matches nothing is a stale entry, so it raises rather than shrink the list."""
    if repo not in SIBLINGS:
        raise SiblingsError(
            f"no sibling list for {repo} in polish-audit/sibling_lists.py", 1
        )
    entry = SIBLINGS[repo]
    files = set()
    for include in entry["include"]:
        found = _listed(root, include, entry["exclude"])
        if not found:
            raise SiblingsError(f"{include} matched no file in {root}", 1)
        files.update(found)
    return sorted(files)


def print_siblings(repo, root):
    try:
        files = sibling_files(repo, root)
    except SiblingsError as e:
        print(f"polish.py siblings: {e}", file=sys.stderr)
        return e.code
    print("\n".join(files))
    return 0
