"""polish-audit's scripted parts (#2083): which lenses run on a repo, which
paths a fork-owned repo limits them to, and the findings check.

    polish.py lenses <repo-name>
    polish.py fork-paths <repo-root>
    polish.py check <findings.jsonl> [--root <repo-root>]

`check` exits 1 and prints one line per problem; `--root <fork>` (penpa-edit)
also limits the read-only lenses' findings to the paths git gives
`merge=ours` there, and exits 2 on a root with no `merge=ours` line. Any other
argument list exits 2. The lens briefs are `lens-<lens>.md` beside
this file and are prose: nothing here runs a lens.
"""

import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

READ_ONLY_LENSES = ("users-read", "siblings", "tooling", "docs")
DRIVEN = "driven"
DESIGNER = "designer"
ALL_LENSES = (*READ_ONLY_LENSES, DRIVEN, DESIGNER)
BUCKETS = {"verified", "suspected", "observed", "opinion"}
SIZES = {"S", "M", "L"}
# The driven lens's closed category set (lens-driven.md); the report groups on it.
DRIVEN_CATEGORIES = {
    "dead-control",
    "overlap",
    "off-viewport",
    "console-error",
    "slow-response",
    "keyboard-unreachable",
    "focus-trap",
}
# The designer lens's bounds (lens-designer.md § Rounds).
DESIGNER_ROUNDS = 3
DESIGNER_ROUND_CAP = 10
_EVIDENCE = re.compile(r".+:\d+$")

# The siblings lens compares units of one repo; this is the one home of which
# units. A repo with no entry has the lens skipped. `read` names what was read
# to decide each set, so a later reader can tell a read set from a guessed one.
SIBLINGS = {
    "sudokupad-scripts": {
        "what": "the userscripts",
        "read": "#1968's 2026-11-21 polish run, which profiled the repo's userscripts as siblings",
        "include": ["*.user.js"],
        "exclude": [],
    },
    "penpa-edit": {
        "what": "the solve-UI modules and the CI issue-filing scripts, both fork-owned",
        "read": "#1968's 2026-11-23 read of penpa-edit's .gitattributes merge=ours paths and the four .github/scripts filers",
        "include": [
            "docs/ui/**",
            "docs/js/*.js",
            ".github/scripts/file-issue-once.sh",
            ".github/scripts/file-upstream-triage.sh",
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
            "(the userscript deploy rule)"
        ),
        # The stubs are siblings of each other (one header shape each); the
        # page modules are siblings of the html they drive.
        "include": [
            "*.user.js",
            "caption.html",
            "chat.html",
            "control.html",
            "index.html",
            "output.html",
            "caption-page.mjs",
            "chat-page.mjs",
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
        "include": ["examples/*/*"],
        "exclude": [
            "examples/_shared/**",
            "examples/*/.golden/**",
            "examples/*/PUZZLE_LINK*",
            "examples/*/gen_*.json",
        ],
    },
}


def lens_plan(repo):
    """[(lens, skip reason or None)] for the four read-only lenses on `repo`,
    a repo name. Only the siblings lens can be skipped."""
    skip = (
        None
        if repo in SIBLINGS
        else f"no sibling list for {repo} in polish-audit/polish.py"
    )
    return [(lens, skip if lens == "siblings" else None) for lens in READ_ONLY_LENSES]


def fork_owned_patterns(gitattributes_text):
    """The patterns of the `.gitattributes` lines that set `merge=ours`."""
    patterns = []
    for line in gitattributes_text.splitlines():
        parts = line.split()
        if (
            len(parts) >= 2
            and not parts[0].startswith("#")
            and "merge=ours" in parts[1:]
        ):
            patterns.append(parts[0])
    return patterns


class ForkRootError(Exception):
    """`--root` names no fork: no git checkout there, or no `merge=ours` line in
    its `.gitattributes`. Every row would read as outside the fork, so the check
    refuses instead of flagging them all."""


def fork_root(root):
    """`root` checked as a fork checkout whose `.gitattributes` sets `merge=ours`
    on at least one pattern; raises ForkRootError naming what is missing."""
    path = Path(root) / ".gitattributes"
    if not path.is_file():
        raise ForkRootError(
            f"{root} has no .gitattributes: --root is for a fork repo (penpa-edit)"
        )
    with path.open(encoding="utf-8") as f:
        if not fork_owned_patterns(f.read()):
            raise ForkRootError(f"{path} marks no path merge=ours")
    return root


def not_fork_owned(paths, root):
    """The paths among `paths` (repo-relative) that git does not give
    `merge=ours` in the checkout at `root`, read with `git check-attr`, so the
    pattern rules are git's own."""
    if not paths:
        return []
    out = subprocess.run(
        ["git", "-C", root, "check-attr", "-z", "merge", "--", *paths],
        capture_output=True,
        text=True,
    )
    if out.returncode != 0:
        raise ForkRootError(f"git check-attr failed in {root}: {out.stderr.strip()}")
    fields = out.stdout.rstrip("\0").split("\0")
    values = dict(zip(fields[0::3], fields[2::3], strict=True))
    return [p for p in paths if values.get(p) != "ours"]


def _designer_problems(row):
    extra = row["extra"]
    problems = []
    if row.get("bucket") != "opinion":
        problems.append("a designer finding's bucket is opinion")
    problems.extend(
        f"a designer finding needs {key}, a non-empty string"
        for key in ("trying", "saw", "change", "cost", "evidence")
        if not isinstance(extra.get(key), str) or not extra[key]
    )
    ruling = extra.get("ruling", "")
    if ruling is not None and (not isinstance(ruling, str) or not ruling):
        problems.append(
            "ruling is required: the ruling the finding conflicts with and its "
            "date, or null for none"
        )
    if _designer_round(row) is None:
        problems.append(
            f"round {extra.get('round')!r} is not a round from 1 to {DESIGNER_ROUNDS}"
        )
    return problems


def _designer_round(row):
    """The round a designer row carries; None for a row of another lens and for
    a round that is no integer from 1 to DESIGNER_ROUNDS."""
    extra = row.get("extra")
    if not isinstance(extra, dict) or extra.get("lens") != DESIGNER:
        return None
    number = extra.get("round")
    if type(number) is not int or not 1 <= number <= DESIGNER_ROUNDS:
        return None
    return number


def _row_problems(row, root):
    problems = []
    extra = row.get("extra")
    if not isinstance(extra, dict):
        return ["extra must be an object carrying the lens"]
    lens = extra.get("lens")
    if lens not in ALL_LENSES:
        problems.append(f"lens {lens!r} is not one of {', '.join(ALL_LENSES)}")
    if row.get("bucket") not in BUCKETS:
        problems.append(
            f"bucket {row.get('bucket')!r} is not one of {', '.join(sorted(BUCKETS))}"
        )
    problems.extend(
        f"{key} is required, a non-empty string"
        for key in ("file", "category", "summary", "failure")
        if not isinstance(row.get(key), str) or not row[key]
    )
    if not isinstance(row.get("line"), int) or isinstance(row.get("line"), bool):
        problems.append("line must be an integer")
    if lens == DRIVEN:
        if row.get("bucket") != "observed":
            problems.append("a driven finding's bucket is observed")
        if row.get("category") not in DRIVEN_CATEGORIES:
            problems.append(
                f"category {row.get('category')!r} is not a driven category "
                f"({', '.join(sorted(DRIVEN_CATEGORIES))})"
            )
        problems.extend(
            f"a driven finding names what it did and saw: {key} is missing"
            for key in ("did", "saw")
            if not extra.get(key)
        )
        shot = extra.get("evidence")
        if shot is not None and not isinstance(shot, str):
            problems.append("a driven finding's evidence is one screenshot path")
        # A driven finding cites the running product, not the tree: it reads no
        # code, so the fork-owned scope (a limit on what a lens reads) is not
        # asked of it.
        return problems
    if lens == DESIGNER:
        # Cites the running product too, so no fork-owned scope either.
        return problems + _designer_problems(row)
    if row.get("bucket") in ("observed", "opinion"):
        problems.append(
            "only the driven lens observes and only the designer lens gives "
            "opinions; a read finding's bucket is verified or suspected"
        )
    evidence = extra.get("evidence")
    if not isinstance(evidence, list) or not evidence:
        problems.append("evidence is a list of path:line, one per side")
        evidence = []
    else:
        problems.extend(
            f"evidence {item!r} is not path:line"
            for item in evidence
            if not isinstance(item, str) or not _EVIDENCE.match(item)
        )
        if row.get("bucket") == "verified" and len(evidence) < 2:
            problems.append("a verified finding cites two sides of evidence")
    if extra.get("size") not in SIZES:
        problems.append(f"size {extra.get('size')!r} is not one of S, M, L")
    if not extra.get("change"):
        problems.append("change (the proposed change) is required")
    if root is not None and isinstance(row.get("file"), str):
        paths = [row["file"]] + [
            e.rsplit(":", 1)[0] for e in evidence if isinstance(e, str)
        ]
        outside = not_fork_owned(paths, root)
        if outside:
            problems.append(
                f"{outside[0]} is not fork-owned (git gives it no merge=ours)"
            )
    return problems


def check_findings(path, root=None):
    """Problems in the findings file at `path`, as `line N: <what>` strings, plus
    `round N: <what>` for a designer round over its cap; [] means every row
    parses under the schema. An unparseable line is a
    problem, never skipped. A missing file raises OSError. `root`, a fork
    checkout from `fork_root`, also holds every read-only row's paths to the
    paths it marks `merge=ours`."""
    problems = []
    rounds = Counter()
    with Path(path).open(encoding="utf-8") as f:
        for number, line in enumerate(f.read().splitlines(), 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                row = None
            if not isinstance(row, dict):
                problems.append(f"line {number}: not a JSON object")
                continue
            problems += [f"line {number}: {p}" for p in _row_problems(row, root)]
            rounds[_designer_round(row)] += 1
    problems += [
        f"round {number}: {rounds[number]} designer findings, over {DESIGNER_ROUND_CAP}"
        for number in range(1, DESIGNER_ROUNDS + 1)
        if rounds[number] > DESIGNER_ROUND_CAP
    ]
    return problems


def main(argv):
    if len(argv) == 3 and argv[1] == "lenses":
        if "/" in argv[2] or argv[2] in (".", ".."):
            print(f"lenses takes a repo name, not a path: {argv[2]}", file=sys.stderr)
            return 2
        for lens, skip in lens_plan(argv[2]):
            print(f"{lens}: {'skipped: ' + skip if skip else 'run'}")
        return 0
    if len(argv) == 3 and argv[1] == "fork-paths":
        with (Path(argv[2]) / ".gitattributes").open(encoding="utf-8") as f:
            print("\n".join(fork_owned_patterns(f.read())))
        return 0
    if argv[1:2] == ["check"] and (
        len(argv) == 3 or (len(argv) == 5 and argv[3] == "--root")
    ):
        try:
            root = fork_root(argv[4]) if len(argv) == 5 else None
            problems = check_findings(argv[2], root)
        except ForkRootError as e:
            print(f"polish.py check: {e}", file=sys.stderr)
            return 2
        print("\n".join(problems) if problems else "ok")
        return 1 if problems else 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
