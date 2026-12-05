#!/usr/bin/env python3
"""Weekly Gemini audit: one Gemini review over the merged PRs that skipped the merge-time pass
for size, the reserve ceiling or an unmeasurable PR, and the audit mark that says where the next
starts.

    gemini-audit.py run  [--base REF] [--ledger PATH] [--cache DIR] [--log PATH]
                         [--timeout-seconds S] [--dry-run [--simulate-status N] [--simulate-out FILE]]
    gemini-audit.py mark --sha SHA [--date YYYY-MM-DD] [--log PATH]

Run from a checkout of the audited repo; its name is the review cache's directory name, taken from
the common `.git` as `multi-axis-code-review/SKILL.md` does. The procedure around it, when to run
it and confirming and filing the findings, is `implement/gemini-audit.md`.

`run` takes these steps in order, and every one that stops the run appends one `gemini-audit` ledger
row saying why, so a week with no audit is never read as a week audited clean:

  1. `gemini-usage-gate.py --audit`. Capped (20) or unknown (30): stop with that status. Its line,
     which names the `gemini-weekly` reset, is printed either way.
  2. This repo's audit mark from the audit log (`- <repo>: <date> <sha>`), then
     `gemini-audit-range.py` from it. Nothing skipped since the mark: say it audited nothing, since
     the range is empty, and stop with 3. Nothing to
     audit but skipped tickets the range script left out (no single merge commit closes them):
     stop with 6, never 3, since an undated skip is not one known to be audited.
  3. The brief: what the range is, each audited ticket, rendered with `implement/SKILL.md`'s own
     jq program, then the controller-context appendix.
  4. The review, between two live usage readings: `gemini-gate-run.py`'s own `review`, so the audit
     has the pass's model, schema, message limit and refusals, over the brief and the diff from the
     range's oldest merge's parent to its newest merge, read in a disposable copy at that merge.
     `agy`'s quota error is a cap: stop with 20, no record. Nothing is posted to the merged PRs.
  5. The record and the ledger audit row. A run with no reading (the runner's list: the print
     timeout, an empty answer, a message the model did not see whole, and the rest) is recorded
     with a non-zero status: stop with 4, never zero findings. Output the ledger cannot read as
     findings: stop with 5, and the controller reads the `.out` itself.

Exit 0 prints each finding with the audited PRs whose merge touched its file, every left-out
ticket as `left out: ticket #<t>`, and a `next:` line naming the sha the mark moves to once the
controller has confirmed and filed them. Exit 5 prints the same `next:` line; the controller reads
the findings from the `.out` itself. Exits 0 and 5 are the runs whose findings are filed; no other
exit is, and nothing here moves the mark. A usage, git, `gh`, `jq` or ledger error is 2, recorded
like any stop, except outside a git checkout, where there is no repo to record it under. An error
after Gemini ran names the run's record, so the controller appends its row rather than relaunching.

`--dry-run` replaces only the `agy` review: the launch step writes `--simulate-out` (default a
no-findings output) and exits `--simulate-status` (default 0), so every branch walks without
spending quota. It needs `--ledger` and `--cache` named, so a dry run never writes the real ledger.

`mark` rewrites this repo's mark line to `--sha` (default date today), refusing a sha that is not a
commit here or that does not descend from the current mark; a repo with no line gets one.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
GATE = HERE / "gemini-usage-gate.py"
RANGE = HERE / "gemini-audit-range.py"
AUDIT_LOG = HERE.parent / "docs" / "research" / "2026-12-05-gemini-audit-log.md"
SKILL = HERE / "SKILL.md"
LEDGER_CLI = HERE.parent / "multi-axis-code-review" / "review_ledger.py"

sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "multi-axis-code-review"))
sys.path.insert(0, str(HERE.parent / "common"))
from review_cache import REVIEWS_ROOT, CacheDirError, repo_for_checkout
from review_ledger import DEFAULT_LEDGER, parse_gemini_out
from shellcmd import CmdError, default_branch, git, origin_slug
from tracker import GhTracker, TrackerError


def load_runner():
    """`gemini-gate-run.py`, loaded by path since its name is no module name."""
    spec = importlib.util.spec_from_file_location(
        "gemini_gate_run", HERE / "gemini-gate-run.py"
    )
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    return runner


RUNNER = load_runner()
OK, ERROR, EMPTY, REFUSED, UNREADABLE, UNMATCHED = 0, 2, 3, 4, 5, 6
CAPPED, UNKNOWN = 20, 30
# The skip reason of an audit with nothing to review, one word like the gate's `size` and `ceiling`.
EMPTY_REASON = "empty"
# What an empty range prints, so exit 3 never reads as a week reviewed clean.
AUDITED_NOTHING = (
    "audited nothing: the range since the mark is empty, so no PR was reviewed"
)
# `implement/SKILL.md`'s ticket read, whose jq program renders a ticket and its comments; the audit
# runs that program rather than a copy of it.
FETCH_RE = re.compile(r"--json body,comments --jq '(?P<program>.*?)'\n", re.DOTALL)
_MARK_RE = re.compile(
    r"^- (?P<repo>[\w.-]+): (?P<date>\d{4}-\d{2}-\d{2}) (?P<sha>[0-9a-f]{40})$",
    re.MULTILINE,
)
_LEFT_OUT_RE = re.compile(r"ticket #(\d+) \(\S+\) left out")


class Merge(NamedTuple):
    """One audited PR: its squash merge on the base, the ticket it closed, why its pass was skipped."""

    pr: int
    ticket: int
    reason: str
    sha: str


class Span(NamedTuple):
    """The range Gemini reviews: the oldest audited merge's parent to the newest audited merge."""

    base: str
    newest: str

    def __str__(self) -> str:
        return f"{self.base}..{self.newest}"


class Stop(Exception):
    """A step that ends the run: its exit status, and the reason its ledger skip row carries."""

    def __init__(self, status: int, reason: str, hint: str = ""):
        super().__init__(reason)
        self.status, self.reason, self.hint = status, reason, hint


def repo_name() -> str:
    """This checkout's folded repo name, by `review_cache`'s one rule; a failure is a CmdError here."""
    try:
        return repo_for_checkout(Path.cwd())
    except CacheDirError as e:
        raise CmdError(str(e)) from e


def append_row(ledger: Path, repo: str, *args: str) -> None:
    r = subprocess.run(
        [
            sys.executable,
            LEDGER_CLI,
            "append",
            "--repo",
            repo,
            "--type",
            "gemini-audit",
            "--ledger",
            str(ledger),
            *args,
        ],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        raise Stop(ERROR, f"ledger append failed: {r.stderr.strip()}")


def gate() -> None:
    r = subprocess.run(
        [sys.executable, GATE, "--audit"], capture_output=True, text=True
    )
    line = r.stdout.strip()
    if r.returncode == OK:
        print(line)
    if r.returncode in (CAPPED, UNKNOWN):
        raise Stop(r.returncode, line)
    if r.returncode != OK:
        raise Stop(
            ERROR, f"usage gate exited {r.returncode}: {line or r.stderr.strip()}"
        )


def read_mark(log: Path, repo: str) -> str:
    """The newest sha the last audit of `repo` covered, from its line in the audit log."""
    try:
        text = log.read_text()
    except OSError as e:
        raise Stop(ERROR, f"audit log {log}: {e}") from None
    shas = [m["sha"] for m in _MARK_RE.finditer(text) if m["repo"] == repo]
    if len(shas) != 1:
        if not shas:
            raise Stop(
                ERROR,
                f"no audit mark for {repo} in {log}",
                hint="write it with `gemini-audit.py mark --sha <the newest merge already reviewed>` "
                "from this checkout",
            )
        raise Stop(ERROR, f"{len(shas)} audit marks for {repo} in {log}, not one")
    return shas[0]


def audit_range(
    ledger: Path, repo: str, mark: str, base: str
) -> tuple[Span, list[Merge], list[int]]:
    """(the range, its merges oldest first, the skipped tickets `gemini-audit-range.py` left out)."""
    r = subprocess.run(
        [
            sys.executable,
            RANGE,
            "--ledger",
            str(ledger),
            "--repo",
            repo,
            "--mark",
            mark,
            "--base",
            base,
        ],
        capture_output=True,
        text=True,
    )
    sys.stderr.write(r.stderr)  # each left-out ticket, with why
    left_out = [int(t) for t in _LEFT_OUT_RE.findall(r.stderr)]
    if r.returncode == EMPTY:
        print(r.stdout.strip())
        if left_out:
            raise Stop(
                UNMATCHED,
                "left out, unaudited: " + ", ".join(f"ticket #{t}" for t in left_out),
            )
        raise Stop(EMPTY, EMPTY_REASON)
    lines = r.stdout.splitlines()
    if r.returncode != OK or not lines or not lines[0].startswith("range "):
        raise Stop(
            ERROR,
            f"gemini-audit-range.py exited {r.returncode}: {r.stderr.strip() or r.stdout.strip()}",
        )
    prs = []
    for line in lines[1:]:
        m = re.fullmatch(r"PR #(\d+) ticket #(\d+) (\S+) ([0-9a-f]{40})", line)
        if not m:
            raise Stop(
                ERROR, f"gemini-audit-range.py printed an unreadable line: {line!r}"
            )
        prs.append(Merge(int(m[1]), int(m[2]), m[3], m[4]))
    if not prs:
        raise Stop(ERROR, "gemini-audit-range.py printed a range and no PR")
    return Span(*lines[0].removeprefix("range ").split("..")), prs, left_out


def render_ticket(slug: str, ticket: int, program: str, tracker=None) -> str:
    """The ticket's body and comments, rendered by `program`, `implement/SKILL.md`'s jq program.
    `tracker` is the issue module's adapter for `slug`, the `gh` one unless a test passes the
    in-memory one."""
    try:
        view = (tracker or GhTracker(slug)).issue_view(ticket, "body,comments")
    except TrackerError as e:
        raise Stop(ERROR, f"gh could not read ticket #{ticket}: {e}") from None
    j = subprocess.run(
        ["jq", "-r", program], input=json.dumps(view), capture_output=True, text=True
    )
    if j.returncode != 0:
        raise Stop(ERROR, f"jq could not render ticket #{ticket}: {j.stderr.strip()}")
    return j.stdout


def brief(slug: str, span: Span, prs: list[Merge]) -> str:
    """The ticket half of what Gemini reads: what the range is, each audited ticket, rendered as
    `implement/SKILL.md` § The Gemini pass renders one, and the controller-context appendix."""
    programs = FETCH_RE.findall(SKILL.read_text())
    if not programs:
        raise Stop(ERROR, f"no `--json body,comments --jq` ticket read in {SKILL}")
    listed = "".join(
        f"- PR #{m.pr} (ticket #{m.ticket}, skipped for {m.reason}): {m.sha}\n"
        for m in prs
    )
    parts = [
        f"# Gemini audit: merged PRs that skipped their own Gemini pass\n\n"
        f"This is not one PR. It is the range {span} on the default branch, holding these squash "
        f"merges, each already merged with no Gemini pass of its own:\n\n{listed}\n"
        f"The range also holds merges that had their own pass; judge those only where a listed PR's "
        f"change meets them. Each listed ticket follows, rendered as its own gate pass would read it.\n"
    ]
    parts += [
        f"\n## PR #{m.pr}: ticket #{m.ticket}\n\n{render_ticket(slug, m.ticket, programs[0])}"
        for m in prs
    ]
    parts.append(
        "\n## Controller context — written by the controller, not part of the ticket\n\n"
        "**Open sibling branches.** None: every PR in this range is merged to the default branch, "
        "and nothing in it is split onto an open branch.\n\n"
        "**Posture.** The code under review is live in the tree; its posture is what the tree implies.\n"
    )
    return "".join(parts)


def github_slug() -> str:
    slug = origin_slug(".")
    if not slug:
        raise Stop(ERROR, "origin is not a GitHub repo")
    return slug


def usage_percent() -> str:
    """A live usage reading, `<percent> <resetsAt>` or `unknown`, as a pass record holds it."""
    return (
        subprocess.run(
            [sys.executable, GATE, "--percent"], capture_output=True, text=True
        ).stdout.strip()
        or "unknown"
    )


def launch(args, span: Span, body: Path, turns: list[dict]) -> tuple[int, str]:
    """Review `span` with the brief at `body`: (the run's status, its `.out` text). `turns` is
    filled with each message's tokens."""
    if args.dry_run:
        text = (
            args.simulate_out.read_text()
            if args.simulate_out
            else "No material findings (dry run: Gemini was not launched).\n"
        )
        return args.simulate_status or 0, text
    try:
        _, text = RUNNER.review(
            body.read_text(), span.base, span.newest, args.timeout_seconds, turns
        )
    except RUNNER.QuotaReached as e:
        raise Stop(CAPPED, f"agy quota reached: {e}") from None
    except RUNNER.NoReading as e:
        return e.status, f"Gemini error: {' '.join(str(e).split())}\n"
    return OK, text


def report(findings: list[dict], prs: list[Merge]) -> None:
    files = {
        m.pr: set(git(["show", "--name-only", "--format=", m.sha]).stdout.split())
        for m in prs
    }
    for k, f in enumerate(findings, 1):
        if not f["file"]:
            where = "names no file"
        else:
            where = (
                ", ".join(
                    f"PR #{m.pr} ticket #{m.ticket}"
                    for m in prs
                    if any(
                        p == f["file"] or p.endswith("/" + f["file"])
                        for p in files[m.pr]
                    )
                )
                or f"no audited PR touched {f['file']}"
            )
        print(f"finding {k} [{f['severity']}] {f['title']} ({f['file']}) — {where}")


def cmd_run(args) -> int:
    if args.dry_run and (args.ledger is None or args.cache is None):
        print(
            "gemini-audit: --dry-run needs --ledger and --cache named", file=sys.stderr
        )
        return ERROR
    if not args.dry_run and (
        args.simulate_status is not None or args.simulate_out is not None
    ):
        print(
            "gemini-audit: --simulate-status and --simulate-out are for --dry-run; without it Gemini "
            "would launch",
            file=sys.stderr,
        )
        return ERROR
    try:
        repo = repo_name()
    except CmdError as e:
        print(
            f"gemini-audit: not in a git checkout, so no repo to record under: {e}",
            file=sys.stderr,
        )
        return ERROR
    ledger = args.ledger or DEFAULT_LEDGER
    try:
        gate()
        base = args.base or default_branch(".")
        span, prs, left_out = audit_range(
            ledger, repo, read_mark(args.log or AUDIT_LOG, repo), base
        )
        print(f"audit range {span}: {', '.join(f'PR #{m.pr}' for m in prs)}")
        cache = args.cache or REVIEWS_ROOT / repo
        cache.mkdir(parents=True, exist_ok=True)
        stem = cache / f"gemini-audit-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}"
        body = stem.with_name(stem.name + "-brief.md")
        body.write_text(brief(github_slug(), span, prs))
        out, record = stem.with_suffix(".out"), stem.with_suffix(".json")
        usage_before, started = usage_percent(), datetime.now(UTC).isoformat()
        turns = []
        status, text = launch(args, span, body, turns)
    except (OSError, CmdError) as e:  # a missing `gh` or `jq`, or a failed git
        return stopped(Stop(ERROR, str(e)), ledger, repo)
    except Stop as stop:
        return stopped(stop, ledger, repo)
    # Gemini ran: from here a failure is never recorded as an audit not launched.
    out.write_text(text)
    record.write_text(
        json.dumps(
            {
                "prs": [m.pr for m in prs],
                "range": str(span),
                "status": status,
                "left_out": left_out,
                "launch_sha": span.newest,
                "body_sha256": hashlib.sha256(body.read_bytes()).hexdigest(),
                "started": started,
                "completed": datetime.now(UTC).isoformat(),
                "usage_before": usage_before,
                "usage_after": usage_percent(),
                "tokens": RUNNER.agy_session.totals(turns),
                "message_tokens": turns,
                "dry_run": args.dry_run,
            }
        )
        + "\n"
    )
    try:
        append_row(ledger, repo, "--record", str(record))
        if status != 0:
            print(f"Gemini audit run refused: status {status}; its output is {out}")
            print("the audit mark does not move", file=sys.stderr)
            return REFUSED
        findings, why = parse_gemini_out(out.read_text())
        for t in left_out:
            print(
                f"left out: ticket #{t}, not in this audit: no single merge commit on {base} closes it"
            )
        if findings is None:
            print(
                f"Gemini output unreadable as findings ({why}): read it yourself: {out}"
            )
        elif not findings:
            print(f"no material findings; output {out}")
        else:
            report(findings, prs)
    except (Stop, CmdError) as failed:
        print(
            f"gemini-audit: {failed}; Gemini already ran: its record is {record} and its output {out}",
            file=sys.stderr,
        )
        return ERROR
    print(
        f"next: confirm and file each finding (implement/gemini-audit.md), then "
        f"`gemini-audit.py mark --sha {span.newest}`"
    )
    return OK if findings is not None else UNREADABLE


def stopped(stop: Stop, ledger: Path, repo: str) -> int:
    """End the run on `stop`: say why, and record it as an audit not launched."""
    if stop.status == ERROR:
        print(f"gemini-audit: {stop.reason}", file=sys.stderr)
        if stop.hint:
            print(f"gemini-audit: {stop.hint}", file=sys.stderr)
    elif stop.status == EMPTY:
        print(AUDITED_NOTHING)
    else:
        print(stop.reason)
    try:
        append_row(ledger, repo, "--skip-reason", stop.reason)
    except Stop as failed:
        print(f"gemini-audit: {failed.reason}", file=sys.stderr)
        return ERROR
    print("the audit mark does not move", file=sys.stderr)
    return stop.status


def cmd_mark(args) -> int:
    """Move this repo's audit mark to `--sha`, or add its line after the last mark line."""
    log = args.log or AUDIT_LOG
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", args.date):
            raise Stop(
                ERROR,
                f"--date {args.date!r} is not YYYY-MM-DD, so the next run could not read the mark",
            )
        repo = repo_name()
        r = git(
            ["rev-parse", "--verify", "--quiet", f"{args.sha}^{{commit}}"], ok=(0, 1)
        )
        if r.returncode != 0:
            raise Stop(ERROR, f"--sha {args.sha} is not a commit in this checkout")
        sha = r.stdout.strip()
        text = log.read_text()
        marks = list(_MARK_RE.finditer(text))
        if not marks:
            raise Stop(ERROR, f"no audit mark lines in {log}, so nowhere to write one")
        mine = [m for m in marks if m["repo"] == repo]
        if len(mine) > 1:
            raise Stop(ERROR, f"{len(mine)} audit marks for {repo} in {log}, not one")
        if (
            mine
            and git(
                ["merge-base", "--is-ancestor", mine[0]["sha"], sha], ok=(0, 1)
            ).returncode
            != 0
        ):
            raise Stop(
                ERROR, f"{sha} does not descend from the current mark {mine[0]['sha']}"
            )
    except Stop as stop:
        print(f"gemini-audit: {stop.reason}", file=sys.stderr)
        return stop.status
    except CmdError as e:
        print(f"gemini-audit: {e}", file=sys.stderr)
        return ERROR
    except OSError as e:
        print(f"gemini-audit: audit log {log}: {e}", file=sys.stderr)
        return ERROR
    line = f"- {repo}: {args.date} {sha}"
    at = mine[0] if mine else marks[-1]
    text = (
        text[: at.start()] + line + text[at.end() :]
        if mine
        else text[: at.end()] + "\n" + line + text[at.end() :]
    )
    log.write_text(text)
    print(line)
    return OK


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run")
    run.add_argument(
        "--base",
        default=None,
        help="the default branch (default: origin/HEAD, which must be recorded)",
    )
    run.add_argument("--ledger", type=Path)
    run.add_argument("--cache", type=Path)
    run.add_argument("--log", type=Path)
    run.add_argument("--timeout-seconds", type=int, default=RUNNER.TIMEOUT_SECONDS)
    run.add_argument("--dry-run", action="store_true")
    run.add_argument("--simulate-status", type=int)
    run.add_argument("--simulate-out", type=Path)
    mark = sub.add_parser("mark")
    mark.add_argument("--sha", required=True)
    mark.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"))
    mark.add_argument("--log", type=Path)
    args = p.parse_args(argv)
    return cmd_run(args) if args.cmd == "run" else cmd_mark(args)


if __name__ == "__main__":
    sys.exit(main())
