"""polish-audit's scripted parts (#2083): which lenses run on a repo, which
paths a fork-owned repo limits them to, the findings check and the designer
lens's report.

    polish.py lenses <repo-name>
    polish.py siblings <repo-name> <repo-root>
    polish.py fork-paths <repo-root>
    polish.py check <findings.jsonl> [--root <repo-root>]
    polish.py render <findings.jsonl> [--notes <text file>]

`siblings` prints the tracked files of `<repo-root>` that `<repo-name>`'s
sibling entry includes and does not exclude, one per line. It exits 1 on a repo
with no entry or no matching file, and 2 where git cannot list the root.

`check` exits 1 and prints one line per problem; `--root <fork>` (penpa-edit)
also limits the read-only lenses' findings to the paths git gives
`merge=ours` there, and exits 2 on a root with no `merge=ours` line.

`render` writes a designer log's short report to `report.html` beside the log
and prints its path; `--notes` adds that file's text, folded, under the tables.
It writes nothing and exits 1, one line per problem, on a log `check` refuses,
a row of another lens, an evidence screenshot that is not there, a notes file
it cannot read, or an empty log with no notes.

Any other argument list exits 2. The lens briefs are `lens-<lens>.md` beside
this file and are prose: nothing here runs a lens.
"""

import html
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "all-audits/harness"))
import pagelib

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
# The words one cell of the designer report's table holds (lens-designer.md
# § Output).
SHORT_FIELDS = ("short_problem", "short_fix")
SHORT_WORD_CAP = 12
_EVIDENCE = re.compile(r".+:\d+$")

# The siblings lens compares units of one repo; this is the one home of which
# units. A repo with no entry has the lens skipped. `read` names what was read
# to decide each set, so a later reader can tell a read set from a guessed one.
# `include` and `exclude` are git glob pathspecs: `*` stops at a `/`, `**` crosses.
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
        "exclude": ["*.e2e.stub.user.js", "*.test.mjs"],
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


class SiblingsError(Exception):
    """git cannot list the root's files."""


def sibling_files(repo, root):
    """The tracked files under `root` that `repo`'s entry names, in git's order."""
    entry = SIBLINGS[repo]
    specs = [f":(glob){p}" for p in entry["include"]]
    specs += [f":(exclude,glob){p}" for p in entry["exclude"]]
    out = subprocess.run(
        ["git", "-C", root, "ls-files", "-z", "--", *specs],
        capture_output=True,
        text=True,
    )
    if out.returncode != 0:
        raise SiblingsError(f"git ls-files failed in {root}: {out.stderr.strip()}")
    return [f for f in out.stdout.split("\0") if f]


def _print_siblings(repo, root):
    if repo not in SIBLINGS:
        print(f"no sibling list for {repo} in polish-audit/polish.py", file=sys.stderr)
        return 1
    try:
        files = sibling_files(repo, root)
    except SiblingsError as e:
        print(f"polish.py siblings: {e}", file=sys.stderr)
        return 2
    if not files:
        print(
            f"polish.py siblings: no sibling file for {repo} in {root}", file=sys.stderr
        )
        return 1
    print("\n".join(files))
    return 0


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
    for key in SHORT_FIELDS:
        text = extra.get(key)
        words = len(text.split()) if isinstance(text, str) else 0
        if not words:
            problems.append(f"a designer finding needs {key}, a few words")
        elif words > SHORT_WORD_CAP:
            problems.append(f"{key} is {words} words, over {SHORT_WORD_CAP}")
    problems.extend(
        f"{key} is required: {what}, or null for none"
        for key, what in (
            ("ruling", "the ruling the finding conflicts with and its date"),
            ("earlier", "the earlier run's finding it returns to"),
        )
        if not _null_or_text(extra.get(key, ""))
    )
    if _designer_round(row) is None:
        problems.append(
            f"round {extra.get('round')!r} is not a round from 1 to {DESIGNER_ROUNDS}"
        )
    return problems


def _null_or_text(value):
    """Null, or a non-empty string: an absent key is neither."""
    return value is None or (isinstance(value, str) and bool(value))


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


class ReportError(Exception):
    """A log the report cannot show whole; the message is one line per problem."""


_REPORT_CSS = (
    "table{border-collapse:collapse;width:100%}"
    "td,th{border-bottom:1px solid #ddd;padding:4px 8px;vertical-align:top;"
    "text-align:left}"
    "td img{width:120px}summary{cursor:pointer}details p{font-size:.9em;margin:.4em 0}"
    ".ruled{font-size:.75em;color:#a60;border:1px solid #a60;border-radius:3px;"
    "padding:0 3px}pre{white-space:pre-wrap}"
)


def _report_row(number, extra, picture):
    tag = ' <span class="ruled">ruled</span>' if extra["ruling"] else ""
    full = "".join(
        f"<p><b>{label}:</b> {html.escape(extra[key])}</p>"
        for label, key in (
            ("Saw", "saw"),
            ("Change", "change"),
            ("Cost", "cost"),
            ("Ruling", "ruling"),
        )
        if extra[key]
    )
    src = html.escape(quote(picture))
    return (
        f"<tr><td>{number}</td>"
        f"<td><details><summary>{html.escape(extra['short_problem'])}{tag}</summary>"
        f"{full}</details></td><td>{html.escape(extra['short_fix'])}</td>"
        f'<td><a href="{src}"><img src="{src}" alt="{number}" loading="lazy">'
        "</a></td></tr>"
    )


def _report_rows(path, folder):
    """The `extra` of every row of the designer log at `path`, in file order.
    Raises ReportError on a log `check` refuses, a row of another lens and an
    evidence screenshot that is not there."""
    problems = check_findings(path)
    if problems:
        raise ReportError("\n".join(problems))
    with Path(path).open(encoding="utf-8") as f:
        rows = [json.loads(line) for line in f.read().splitlines() if line.strip()]
    extras = [row["extra"] for row in rows]
    for number, extra in enumerate(extras, 1):
        if extra["lens"] != DESIGNER:
            problems.append(f"finding {number}: not a designer finding")
        elif not (folder / extra["evidence"]).is_file():
            problems.append(f"finding {number}: no screenshot at {extra['evidence']}")
    if problems:
        raise ReportError("\n".join(problems))
    return extras


def _round_tables(extras, folder):
    rounds = {}
    for extra in extras:
        rounds.setdefault(extra["round"], []).append(extra)
    tables = []
    for round_number, found in sorted(rounds.items()):
        rows = "".join(
            _report_row(
                f"{round_number}.{rank}",
                extra,
                os.path.relpath(folder / extra["evidence"], folder),
            )
            for rank, extra in enumerate(found, 1)
        )
        tables.append(
            f"<h2>Round {round_number}</h2><table>"
            "<tr><th></th><th>Problem</th><th>Fix</th><th>Picture</th></tr>"
            f"{rows}</table>"
        )
    return "".join(tables)


def _notes_block(notes):
    """The run notes, folded; with none given, a line that says so on the page."""
    if notes is None:
        return "<p>No run notes given: what was not covered is not stated.</p>"
    try:
        with Path(notes).open(encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        raise ReportError(f"cannot read the notes: {e}") from e
    return f"<details><summary>Notes</summary><pre>{html.escape(text)}</pre></details>"


def render_report(path, notes=None):
    """Write the designer lens's report for the log at `path` to `report.html`
    beside it, with its assets, and return that path. One table per round, one
    row per finding, numbered round.rank, the rank being the row's place among
    its round's rows. Evidence paths are read from the log's folder. Raises
    ReportError, having written nothing, on a log or notes it cannot show whole."""
    folder = Path(path).resolve().parent
    extras = _report_rows(path, folder)
    if not extras and notes is None:
        raise ReportError("no findings and no notes: say why in a --notes file")
    body = _round_tables(extras, folder) + _notes_block(notes)
    new = sum(1 for extra in extras if extra["earlier"] is None)
    pagelib.copy_assets(folder)
    report = folder / "report.html"
    report.write_text(
        pagelib.page(
            "Designer audit",
            "polish-audit · designer",
            "Designer audit",
            f"{len(extras)} findings, {new} new",
            body,
            extra_css=_REPORT_CSS,
        ),
        encoding="utf-8",
    )
    return report


def main(argv):
    if len(argv) == 3 and argv[1] == "lenses":
        if "/" in argv[2] or argv[2] in (".", ".."):
            print(f"lenses takes a repo name, not a path: {argv[2]}", file=sys.stderr)
            return 2
        for lens, skip in lens_plan(argv[2]):
            print(f"{lens}: {'skipped: ' + skip if skip else 'run'}")
        return 0
    if len(argv) == 4 and argv[1] == "siblings":
        return _print_siblings(argv[2], argv[3])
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
    if argv[1:2] == ["render"] and (
        len(argv) == 3 or (len(argv) == 5 and argv[3] == "--notes")
    ):
        try:
            print(render_report(argv[2], argv[4] if len(argv) == 5 else None))
        except ReportError as e:
            print(e)
            return 1
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
