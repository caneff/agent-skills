"""polish-audit's scripted parts (#2083): which lenses run on a repo, which
paths a fork-owned repo limits them to, and the findings check.

    polish.py lenses <repo-name>
    polish.py fork-paths <repo-root>
    polish.py check <findings.jsonl> [--root <repo-root>]

`check` exits 1 and prints one line per problem; `--root` also limits findings
to the repo's `merge=ours` paths. The lens briefs are `lens-<lens>.md` beside
this file and are prose: nothing here runs a lens.
"""

import json
import os
import re
import sys

READ_ONLY_LENSES = ("users-read", "siblings", "tooling", "docs")
DRIVEN = "driven"
ALL_LENSES = (*READ_ONLY_LENSES, DRIVEN)
BUCKETS = {"verified", "suspected", "observed"}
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
    plan = []
    for lens in READ_ONLY_LENSES:
        skip = None
        if lens == "siblings" and repo not in SIBLINGS:
            skip = f"no sibling list for {repo} in polish-audit/polish.py"
        plan.append((lens, skip))
    return plan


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


def _regex(pattern):
    anchored = pattern.startswith("/") or "/" in pattern.rstrip("/")
    body = pattern.lstrip("/")
    out = ""
    i = 0
    while i < len(body):
        if body.startswith("**", i):
            out += ".*"
            i += 2
        elif body[i] == "*":
            out += "[^/]*"
            i += 1
        elif body[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(body[i])
            i += 1
    return re.compile(("" if anchored else r"(?:.*/)?") + out + "$")


def is_fork_owned(path, patterns):
    """Whether `path` (repo-relative) matches any `merge=ours` pattern, by
    gitattributes rules: a slash anchors the pattern to the root, none matches
    the name at any depth, `*` stops at `/`, `**` does not."""
    return any(_regex(p).match(path) for p in patterns)


def _row_problems(row, fork_owned):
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
    else:
        if row.get("bucket") == "observed":
            problems.append(
                "only the driven lens observes; a read finding is verified or suspected"
            )
        evidence = extra.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            problems.append("evidence is a list of path:line, one per side")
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
    if fork_owned is not None and isinstance(row.get("file"), str):
        paths = [row["file"]] + [
            e.rsplit(":", 1)[0]
            for e in extra.get("evidence") or []
            if isinstance(e, str)
        ]
        for p in paths:
            if not is_fork_owned(p, fork_owned):
                problems.append(
                    f"{p} is not fork-owned (no merge=ours pattern matches)"
                )
                break
    return problems


def check_findings(path, fork_owned=None):
    """Problems in the findings file at `path`, as `line N: <what>` strings;
    [] means every row parses under the schema. An unparseable line is a
    problem, never skipped. A missing file raises OSError. `fork_owned`, a
    pattern list, also holds every row's paths to those patterns."""
    problems = []
    with open(path, encoding="utf-8") as f:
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
            problems += [f"line {number}: {p}" for p in _row_problems(row, fork_owned)]
    return problems


def main(argv):
    if len(argv) >= 3 and argv[1] == "lenses":
        for lens, skip in lens_plan(argv[2]):
            print(f"{lens}: {'skipped: ' + skip if skip else 'run'}")
        return 0
    if len(argv) == 3 and argv[1] == "fork-paths":
        with open(os.path.join(argv[2], ".gitattributes"), encoding="utf-8") as f:
            print("\n".join(fork_owned_patterns(f.read())))
        return 0
    if len(argv) in (3, 5) and argv[1] == "check":
        owned = None
        if len(argv) == 5 and argv[3] == "--root":
            with open(os.path.join(argv[4], ".gitattributes"), encoding="utf-8") as f:
                owned = fork_owned_patterns(f.read())
        problems = check_findings(argv[2], owned)
        print("\n".join(problems) if problems else "ok")
        return 1 if problems else 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
