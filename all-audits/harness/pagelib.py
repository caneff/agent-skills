#!/usr/bin/env python3
"""The one owner of the audit-report page shell.

Every page the harness renders — the sweep index, the mutation sub-index, a
setup-failure page, landed — is the same document: doctype, a head linking
visual-teach's base spine plus the components it uses, and a `<main>` holding
kicker / h1 / lede / body. `page()` is that document and `copy_assets()` puts
the linked files where the relative hrefs point. Nothing else writes a
`<head>`, and nothing else copies assets.

Callers own escaping: `kicker`, `h1`, `lede` and `body` are inserted as HTML
so a caller can put markup in a heading. Escape untrusted text with
`html.escape` before passing it.
"""

import datetime
import html
import itertools
import json
import os
import pathlib
import shutil
import subprocess
import sys

sys.path.insert(
    0, str(pathlib.Path(__file__).absolute().parent / ".." / ".." / "common")
)
import shellcmd

VISUAL_TEACH_ASSETS = os.path.normpath(
    pathlib.Path(__file__).absolute().parent / ".." / ".." / "visual-teach" / "assets"
)


def page(title, kicker, h1, lede, body, *, prefix="", extra_css=""):
    """The full HTML document, as a string.

    `prefix` is the relative path from the page to the folder holding
    `assets/` ("../" for a page one directory down); `extra_css` is the
    page's own `<style>` block, empty for a page that only needs the base.
    An empty `kicker`, `h1` or `lede` renders no element at all.
    """
    head = [
        '<!doctype html>\n<html lang="en">\n<head>\n',
        '<meta charset="utf-8">\n',
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n',
        f"<title>{html.escape(title)}</title>\n",
        f'<link rel="stylesheet" href="{prefix}assets/base/base.css">\n',
        f'<link rel="stylesheet" href="{prefix}assets/components/callout/callout.css">\n',
        f'<script src="{prefix}assets/base/base.js"></script>\n',
    ]
    if extra_css:
        head.append(f"<style>\n{extra_css}\n</style>\n")
    head.append("</head>\n<body>\n<main>\n")
    if kicker:
        head.append(f'<p class="vt-kicker">{kicker}</p>\n')
    if h1:
        head.append(f"<h1>{h1}</h1>\n")
    if lede:
        head.append(f'<p class="vt-lede">{lede}</p>\n')
    return "".join(head) + body + "</main>\n</body>\n</html>\n"


def copy_assets(dest, components=("callout",)):
    """Copy the assets `page()` links into `dest/assets/`, replacing what is
    there. `dest` is the folder holding the page — an index over a collection
    with no reports still gets its own assets this way, rather than hoisting
    a sibling report's copy."""
    assets = pathlib.Path(dest, "assets")
    _replace_tree(pathlib.Path(VISUAL_TEACH_ASSETS, "base"), assets / "base")
    for name in components:
        _replace_tree(
            pathlib.Path(VISUAL_TEACH_ASSETS, "components", name),
            assets / "components" / name,
        )
    return str(assets)


def _replace_tree(src, dest):
    dest = pathlib.Path(dest)
    if dest.is_dir():
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dest)


# Polls until every `.vt-mermaid` holds an svg (mermaid renders async) or the
# budget runs out, then reports each block that is not a clean render. A block
# with no svg, an empty `<svg><g></g></svg>` skeleton left after a mermaid
# runtime crash, or Mermaid's "Syntax error" box counts as failed.
_MERMAID_JS = """(async () => {
  const blocks = [...document.querySelectorAll('.vt-mermaid')];
  const end = Date.now() + %d;
  while (Date.now() < end && blocks.some(b => !b.querySelector('svg'))) {
    await new Promise(r => setTimeout(r, 100));
  }
  const hasMarks = b => !!b.querySelector(
    'svg path, svg rect, svg circle, svg ellipse, svg polygon, svg polyline, svg line, svg text, svg foreignObject'
  );
  return {total: blocks.length,
          failed: blocks.flatMap((b, i) =>
            !b.querySelector('svg') || !hasMarks(b) || b.textContent.includes('Syntax error') ? [i] : [])};
})()"""


def check_mermaid(report_path, *, timeout=20):
    """Render `report_path` headless and return `{"total": n, "failed": [i, ...]}`.

    `failed` holds the 0-based index of every `.vt-mermaid` block that shows
    Mermaid's "Syntax error" box or never rendered an svg. Mermaid fails at
    parse time in the browser, so only a render sees it (#1665). Raises if
    `shot-scraper` is missing or answers something unreadable: a check that
    could not run is not a clean report.
    """
    if not pathlib.Path(report_path).is_file():
        raise RuntimeError(f"no such report: {report_path}")
    js = _MERMAID_JS % (timeout * 1000)
    path = str(pathlib.Path(report_path).resolve())
    # shot-scraper builds `file:<path>` unescaped, so these would be read as a
    # fragment, query or escape and load some other page.
    if any(c in path for c in "#?%"):
        raise RuntimeError(f"cannot render a path holding '#', '?' or '%': {path}")
    try:
        proc = subprocess.run(
            ["shot-scraper", "javascript", path, js],
            capture_output=True,
            text=True,
            timeout=timeout + 60,
        )
    except FileNotFoundError as e:
        raise RuntimeError("shot-scraper is not installed") from e
    if proc.returncode != 0:
        raise RuntimeError(
            f"shot-scraper failed ({proc.returncode}): {proc.stderr.strip()}"
        )
    try:
        result = json.loads(proc.stdout)
    except ValueError:
        result = None
    if (
        not isinstance(result, dict)
        or set(result) != {"total", "failed"}
        or not isinstance(result["total"], int)
        or not isinstance(result["failed"], list)
        or not all(isinstance(i, int) for i in result["failed"])
    ):
        raise RuntimeError(f"unreadable shot-scraper answer: {proc.stdout[:200]!r}")
    return result


# The personal Chrome profile (`flow/claude/VISUAL-INSPECTION.md` § Showing me a
# file). `AUDITS_CHROME` replaces the path, so a test opens nothing real.
CHROME = "/mnt/c/Program Files/Google/Chrome/Application/chrome.exe"


# How long an opener is watched for a failing exit. A Chrome that was not already
# running is the browser itself, and its process lives until the browser is quit.
OPEN_WAIT = 5.0


def _unattended():
    """Why nobody is waiting for this run's pages (#2729), or None. An
    `AUDITS_NO_OPEN` of 1 or 0 settles it; unset, a run from a workspace under
    `.claude/worktrees/` (a worker's) or in a headless Claude session is
    unattended."""
    setting = os.environ.get("AUDITS_NO_OPEN")
    if setting in ("0", "1"):
        return "AUDITS_NO_OPEN=1" if setting == "1" else None
    if os.environ.get("CLAUDE_CODE_ENTRYPOINT", "").startswith("sdk"):
        return "a headless Claude session"
    try:
        parts = pathlib.Path.cwd().parts
    except OSError:
        return "the working directory is gone"
    if (".claude", "worktrees") in itertools.pairwise(parts):
        return "run from a workspace under .claude/worktrees"
    return None


def open_report(path):
    """Open the report at `path` for the owner; an unattended run
    (`_unattended`) opens nothing, and says so unless it was asked to. On WSL that is the personal
    Chrome profile, with no fallback to another opener; elsewhere `open` or
    `xdg-open`. Raises RuntimeError when nothing was started, or the opener
    failed within `OPEN_WAIT` seconds; one still running then is left to run. A
    zero exit from the opener does not prove a window appeared."""
    if not pathlib.Path(path).is_file():
        raise RuntimeError(f"no such report: {path}")
    path = str(pathlib.Path(path).resolve())
    why = _unattended()
    if why:
        if os.environ.get("AUDITS_NO_OPEN") != "1":
            print(
                f"not opened ({why}): {path}; AUDITS_NO_OPEN=0 opens it",
                file=sys.stderr,
            )
        return
    try:
        if shutil.which("wslpath"):
            chrome = os.environ.get("AUDITS_CHROME", CHROME)
            windows = subprocess.run(
                ["wslpath", "-w", path], capture_output=True, text=True, check=True
            ).stdout.strip()
            command = [chrome, "--profile-directory=Default", windows]
        else:
            command = ["open" if sys.platform == "darwin" else "xdg-open", path]
        started = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        code = started.wait(timeout=OPEN_WAIT)
    except subprocess.TimeoutExpired:
        return
    except (OSError, subprocess.CalledProcessError) as e:
        raise RuntimeError(f"could not open {path}: {e}") from e
    if code:
        raise RuntimeError(f"could not open {path}: {command[0]} exited {code}")


def report_dir(skill, where="."):
    """Make and return `<root>/.scratch/<skill>-<timestamp>/`, where `<root>` is
    the top of the git workspace holding `where`, or `where` itself outside git.

    In a git workspace the folder is git-ignored when this returns: a repo that
    does not ignore `.scratch/` gets the entry in its local `info/exclude`, so
    no tracked file changes. Raises RuntimeError when `where` is no folder, git
    cannot answer, or the folder still would not be ignored."""
    where = pathlib.Path(where).absolute()
    if not where.is_dir():
        raise RuntimeError(f"no such folder: {where}")
    try:
        r = shellcmd.git(
            ["-C", str(where), "rev-parse", "--show-toplevel"], ok=(0, 128)
        )
        in_git = r.returncode == 0
        if not in_git and "not a git repository" not in r.stderr:
            raise RuntimeError(f"git cannot read {where}: {r.stderr.strip()}")
        root = pathlib.Path(r.stdout.strip()) if in_git else where
        if in_git:
            _ensure_scratch_ignored(root, skill)
        made = _fresh_dir(root / ".scratch", skill)
    except (shellcmd.CmdError, OSError) as e:
        raise RuntimeError(f"cannot make a report folder under {where}: {e}") from e
    return str(made)


def _fresh_dir(scratch, skill):
    """A new `<skill>-<timestamp>` folder under `scratch`, numbered when two
    runs share a second."""
    scratch.mkdir(exist_ok=True)
    stem = f"{skill}-{datetime.datetime.now():%Y%m%d-%H%M%S}"
    made, n = scratch / stem, 1
    while True:
        try:
            made.mkdir()
            return made
        except FileExistsError:
            n += 1
            made = scratch / f"{stem}-{n}"


def _ensure_scratch_ignored(root, skill):
    """Leave `<root>/.scratch/` git-ignored, adding the entry to the local
    `info/exclude` when no rule covers it. Raises RuntimeError, with that file
    as it was, when the entry does not take."""
    probe = str(root / ".scratch" / skill / "report.html")

    def ignored():
        r = shellcmd.git(["-C", str(root), "check-ignore", "-q", probe], ok=(0, 1))
        return r.returncode == 0

    if ignored():
        return
    named = shellcmd.git(
        ["-C", str(root), "rev-parse", "--git-path", "info/exclude"]
    ).stdout.strip()
    exclude = root / named  # an absolute answer (a linked worktree) stands alone
    exclude.parent.mkdir(parents=True, exist_ok=True)
    held = exclude.read_bytes() if exclude.is_file() else b""
    gap = b"" if not held or held.endswith(b"\n") else b"\n"
    exclude.write_bytes(held + gap + b"/.scratch/\n")
    if not ignored():
        exclude.write_bytes(held)
        raise RuntimeError(
            f"{root / '.scratch'} is not ignored, even with /.scratch/ in "
            "info/exclude: a .gitignore rule re-includes it"
        )


_USAGE = (
    "usage: pagelib.py check-mermaid|open <report.html>\n"
    "       pagelib.py report-dir <skill> [folder]"
)


def main(argv):
    """`report-dir`: print the new report folder and exit 0; 2 none was made.
    `open`: exit 0 an opener ran, 2 nothing was opened.
    `check-mermaid`: exit 0 clean, 1 a block failed, 2 usage or the check could
    not run, 3 no `vt-mermaid` block found (nothing was checked, so not
    clean)."""
    if len(argv) in (3, 4) and argv[1] == "report-dir":
        try:
            print(report_dir(*argv[2:]))
        except RuntimeError as e:
            print(e, file=sys.stderr)
            return 2
        return 0
    if len(argv) != 3 or argv[1] not in ("check-mermaid", "open"):
        print(_USAGE, file=sys.stderr)
        return 2
    if argv[1] == "open":
        try:
            open_report(argv[2])
        except RuntimeError as e:
            print(e, file=sys.stderr)
            return 2
        return 0
    try:
        result = check_mermaid(argv[2])
    except RuntimeError as e:
        print(f"check-mermaid could not run: {e}", file=sys.stderr)
        return 2
    for i in result["failed"]:
        print(
            f"block {i + 1} of {result['total']}: Mermaid syntax error or not rendered"
        )
    if result["failed"]:
        return 1
    if result["total"] == 0:
        print("no vt-mermaid block found: nothing was checked")
        return 3
    print(f"{result['total']} mermaid blocks rendered clean")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
