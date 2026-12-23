#!/usr/bin/env python3
"""Bordered ASCII-table statusline for Claude Code and Antigravity CLI (agy).

Reads the session JSON on stdin and draws a real box-drawing grid: data rows
sharing one set of column dividers, so the ``│`` lines up top-to-bottom like
a table.

Data comes from the JSON directly (model, context_window, git) plus the
segment helper scripts, which each read the same JSON on stdin and print one
value. We fan the raw stdin bytes out to each.
"""

from __future__ import annotations

import importlib.util
import json
import math
import os
import re
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

ANSI = re.compile(r"\x1b\[[0-9;]*m")

PURPLE, CYAN, GREEN, PINK = "BD93F9", "8BE9FD", "50FA7B", "FF79C6"
ORANGE, YELLOW, FG = "FFB86C", "F1FA8C", "F8F8F2"
RED = "FF5555"


def paint(text: str, hex_: str) -> str:
    r, g, b = (int(hex_[i : i + 2], 16) for i in (0, 2, 4))
    return f"\x1b[38;2;{r};{g};{b}m{text}\x1b[0m"


HERDR_TIMEOUT = 1.0
NOT_MAIN_HEX = "FF1493"
CFG = Path(__file__).resolve().parent / "helpers"


def run(cmd: list[str], stdin: bytes, cwd: str | None = None) -> str:
    """Run a helper, feed it the session JSON, return its trimmed stdout."""
    try:
        out = subprocess.run(
            cmd, input=stdin, capture_output=True, timeout=1.5, cwd=cwd
        ).stdout
        return ANSI.sub("", out.decode("utf-8", "replace")).strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def dwidth(s: str) -> int:
    """Terminal cell width, counting emoji / CJK as 2 and zero-widths as 0."""
    w = 0
    for ch in s:
        o = ord(ch)
        if ch in "️‍" or unicodedata.combining(ch):
            continue  # variation selector, ZWJ, combining mark
        if (
            0x1F300 <= o <= 0x1FAFF
            or 0x2600 <= o <= 0x27BF
            or 0x2B00 <= o <= 0x2BFF
            or 0x1F1E6 <= o <= 0x1F1FF
            or unicodedata.east_asian_width(ch) in ("W", "F")
        ):
            w += 2
        else:
            w += 1
    return w


def pad(s: str, width: int) -> str:
    return s + " " * max(0, width - dwidth(s))


def parse_usage_fields(line: str) -> tuple[str, str, str, str]:
    """Split `usage-segment.sh all`'s tab-separated line into its 4 fields.

    Pads with blanks on the right so a trailing empty field (dropped by a
    plain ``.split`` when nothing follows the last tab) still comes back as
    "", matching the single-field modes' "blank when absent" contract.
    """
    weekly, wreset, session, breset = (line.split("\t") + [""] * 4)[:4]
    return weekly, wreset, session, breset


def git(cwd: str) -> tuple[str, str, str]:
    """Return (branch-cell, changes-cell, main-repo-root) for the repo at cwd.

    The root is the *main* worktree's directory even when cwd is a linked
    worktree (``.claude/worktrees/...``), so the path cell shows the repo, not
    the worktree. git-common-dir points at the main repo's ``.git`` from any
    worktree; its parent is that main root. Falls back to ``--show-toplevel``
    (the blind-test toast's convention). All blank if cwd is not a git repo.
    """

    def g(args: list[str]) -> str:
        try:
            return (
                subprocess.run(
                    ["git", "-C", cwd, *args],
                    capture_output=True,
                    timeout=1.0,
                )
                .stdout.decode("utf-8", "replace")
                .strip()
            )
        except (OSError, subprocess.SubprocessError):
            return ""

    if not g(["rev-parse", "--git-dir"]):
        return "", "", ""
    branch = g(["symbolic-ref", "--short", "HEAD"]) or g(
        ["rev-parse", "--short", "HEAD"]
    )
    ins = dele = 0
    for line in g(["diff", "HEAD", "--numstat"]).splitlines():
        a, d, *_ = ([*line.split("\t"), "", ""])[:3]
        ins += int(a) if a.isdigit() else 0
        dele += int(d) if d.isdigit() else 0
    common = g(["rev-parse", "--path-format=absolute", "--git-common-dir"])
    root = str(Path(common).parent) if common else g(["rev-parse", "--show-toplevel"])
    return (f"⎇ {branch}" if branch else ""), f"+{ins},-{dele}", root


def context_tokens(transcript: str) -> int | None:
    """Latest context size (tokens) from the transcript's most recent usage.

    0 means no data yet (no path, no file, no usage line); None means the
    transcript could not be read, which must not look like a new session.
    """
    if not transcript:
        return 0
    total = 0
    try:
        p = Path(transcript)
        if not p.exists():  # raises on an unsearchable parent directory
            return 0
        for line in p.read_text("utf-8", "replace").splitlines():
            try:
                u = json.loads(line).get("message", {}).get("usage")
                if u:
                    total = (
                        u.get("input_tokens", 0)
                        + u.get("cache_read_input_tokens", 0)
                        + u.get("cache_creation_input_tokens", 0)
                    )
            except (ValueError, AttributeError, TypeError):
                continue  # a torn, non-object or non-numeric line is skipped
    except OSError:
        return None
    return total


def context_window_tokens(data: dict) -> tuple[bool, int | None]:
    """Read context tokens from stdin's `context_window.current_usage` (agy).

    Returns ``(handled, tokens)``. ``handled`` is False when `context_window`
    or `current_usage` is absent (or when a non-agy payload passes null
    `current_usage`) so callers fall back to `transcript_path`. A malformed
    block, empty/unrecognized usage dict, or invalid count returns
    ``(True, None)`` rather than looking like a new session.
    """
    if "context_window" not in data or data["context_window"] is None:
        return False, None
    cw = data["context_window"]
    if not isinstance(cw, dict):
        return True, None
    if "current_usage" not in cw:
        return False, None
    usage = cw["current_usage"]
    if usage is None:
        return (True, 0) if data.get("product") == "antigravity" else (False, None)
    if not isinstance(usage, dict):
        return True, None
    total = 0
    seen = False
    for key in (
        "input_tokens",
        "cache_read_input_tokens",
        "cache_creation_input_tokens",
    ):
        if key not in usage or usage[key] is None:
            continue
        v = usage[key]
        if (
            isinstance(v, bool)
            or not isinstance(v, (int, float))
            or not math.isfinite(v)
            or v < 0
        ):
            return True, None
        total += int(v)
        seen = True
    if not seen:
        return True, None
    return True, total


def frame_color(tokens: int | None) -> str:
    """Green → yellow (≥140k) → red (≥180k) by absolute context size.

    None (unreadable transcript) is orange, distinct from the purple of a
    session with no data yet.
    """
    if tokens is None:
        return ORANGE
    if tokens <= 0:
        return PURPLE  # no data yet
    if tokens >= 180_000:
        return RED
    if tokens >= 140_000:
        return YELLOW
    return GREEN


def table(rows: list[list[tuple[str, str]]], frame: str) -> str:
    """Render equal-column (text, color) rows as a colored box-drawing grid.

    Rounded corners; frame color signals context fill; each cell painted in its
    own color. Widths are measured on the raw text, so the color codes never
    shift the borders.
    """
    cols = max(len(r) for r in rows)
    rows = [r + [("", FG)] * (cols - len(r)) for r in rows]
    w = [max(dwidth(r[c][0]) for r in rows) for c in range(cols)]
    seg = ["─" * (x + 2) for x in w]
    bar = paint("│", frame)
    top = paint("╭" + "┬".join(seg) + "╮", frame)
    mid = paint("├" + "┼".join(seg) + "┤", frame)
    bot = paint("╰" + "┴".join(seg) + "╯", frame)
    body = [
        bar
        + bar.join(f" {paint(pad(t, w[c]), col)} " for c, (t, col) in enumerate(r))
        + bar
        for r in rows
    ]
    lines = [top]
    for i, b in enumerate(body):
        lines.append(b)
        lines.append(mid if i < len(body) - 1 else bot)
    return "\n".join(lines)


def write_usage_cache(data: object) -> None:
    """Keep the `rate_limits` block for `multi-axis-code-review/claude-usage-gate.py`."""
    try:
        spec = importlib.util.spec_from_file_location(
            "claude_usage", CFG / "claude-usage.py"
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.write_cache(data, time.time())
    except (OSError, ImportError, SyntaxError) as e:
        # claude-usage-gate reads this cache; a failure here leaves it stale.
        print(
            f"table-statusline: claude-usage cache not written: {e!r}", file=sys.stderr
        )


def herdr_json(*args: str) -> dict:
    """One `herdr` call's `result` object; raises RuntimeError naming the call
    and the cause on a failure of any kind."""
    call = "herdr " + " ".join(args)
    try:
        done = subprocess.run(
            ["herdr", *args], capture_output=True, text=True, timeout=HERDR_TIMEOUT
        )
        if done.returncode:
            raise RuntimeError(
                f"{call} exited {done.returncode}: {done.stderr.strip()}"
            )
        return json.loads(done.stdout)["result"]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as e:
        raise RuntimeError(f"{call} gave no usable result: {e!r}") from e


def not_main_banner(width: int) -> str | None:
    """#3214: in a herdr tab that is not the workspace's first, a hot pink line
    `NOT MAIN <tab label>` padded to `width`; None outside herdr and on a failed
    lookup, which names its cause on stderr. Lookup rules: README."""
    pane_id = os.environ.get("HERDR_PANE_ID")
    if not pane_id:
        return None
    try:
        pane = herdr_json("pane", "get", pane_id)["pane"]
        ws = pane["workspace_id"]
        tabs = herdr_json("tab", "list", "--workspace", ws)["tabs"]
        if not tabs:
            raise RuntimeError(f"herdr tab list --workspace {ws} listed no tabs")
        if tabs[0]["tab_id"] == pane["tab_id"]:
            return None
        label = next((t["label"] for t in tabs if t["tab_id"] == pane["tab_id"]), None)
        if label is None:
            raise RuntimeError(f"tab {pane['tab_id']} is not in the listing for {ws}")
    except (RuntimeError, KeyError, TypeError) as e:
        print(f"table-statusline: herdr tab lookup failed: {e}", file=sys.stderr)
        return None
    label = re.sub(r"[\x00-\x1f\x7f]", " ", str(label))
    text = pad(f" NOT MAIN  {label}", width)
    r, g, b = (int(NOT_MAIN_HEX[i : i + 2], 16) for i in (0, 2, 4))
    return f"\x1b[1;38;2;0;0;0;48;2;{r};{g};{b}m{text}\x1b[0m"


def main() -> None:
    raw = sys.stdin.buffer.read()
    try:
        data = json.loads(raw or b"{}")
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}

    is_agy = data.get("product") == "antigravity"
    if not is_agy:
        write_usage_cache(data)

    model_obj = data.get("model")
    raw_model = model_obj.get("display_name", "") if isinstance(model_obj, dict) else ""
    model = raw_model if isinstance(raw_model, str) else ""
    ws = data.get("workspace")
    ws_dir = ws.get("current_dir") if isinstance(ws, dict) else None
    cwd = ws_dir or data.get("cwd") or "."
    transcript = data.get("transcript_path", "")

    branch, changes, root = git(cwd)
    handled, tokens = context_window_tokens(data)
    if not handled:
        tokens = context_tokens(transcript)
    frame = frame_color(tokens)

    # Two windows, "percent reset" each (reset = leading unit), 7d then 5h:
    # "94% 2d · 6% 3h".
    def lead(reset: str) -> str:
        m = re.match(r"\d+[dhm]", reset)
        return m.group() if m else reset

    def win(pct: str, reset: str) -> str:
        return " ".join(x for x in (pct, lead(reset)) if x)

    def model_cell() -> str:
        # Claude: "Opus 4.8" -> "O 4.8 (M)".
        # agy: "Gemini 4 Neon (High)" -> "Neon (H)" (drop "Gemini <ver>").
        effort = run(["python3", str(CFG / "effort-abbrev.py")], raw)
        if is_agy:
            bare = re.sub(r"\s*\([^)]*\)\s*$", "", model).strip()
            m = re.match(r"Gemini\s+\d[\d.]*\s+(.+)", bare, re.IGNORECASE)
            if m:
                return f"{m.group(1).strip()} {effort}".strip()
        ver = re.search(r"\d[\d.]*", model)
        short = (f"{model[:1]} {ver.group()}") if model and ver else model
        return f"{short} {effort}".strip()

    def usage_cell() -> str:
        # One spawn for all four fields (not `run()`: its `.strip()` would eat
        # a leading/trailing empty field's tab along with it).
        try:
            out = subprocess.run(
                [str(CFG / "usage-segment.sh"), "all"],
                input=raw,
                capture_output=True,
                timeout=1.5,
            ).stdout
            line = ANSI.sub("", out.decode("utf-8", "replace")).rstrip("\n")
        except (OSError, subprocess.SubprocessError):
            line = ""
        weekly, wreset, session, breset = parse_usage_fields(line)
        return " · ".join(x for x in (win(weekly, wreset), win(session, breset)) if x)

    def ctx_cell() -> str:
        if tokens is None:
            return "Ctx ?"  # unreadable transcript
        return f"Ctx {tokens / 1000:.1f}k" if tokens else "Ctx —"

    def gemini_cell() -> str:
        # Gemini's quota: labelled in Claude because the unlabelled cell next to
        # it is Claude's; unlabelled in agy where it is the only quota cell. A
        # helper that printed nothing is unknown, not absent.
        got = run(["python3", str(CFG / "gemini-usage.py")], raw) or "?"
        return got if is_agy else f"Gem {got}"

    quota_cells = (
        [(PINK, gemini_cell)] if is_agy else [(PINK, usage_cell), (YELLOW, gemini_cell)]
    )
    cells = [
        (PURPLE, model_cell),
        # Project name only, matching the blind-test toast's `Path(cwd).name`
        # convention; fed the main root so a linked worktree collapses to the
        # project name too, not the worktree's.
        (CYAN, lambda: Path(root or cwd).name),
        (ORANGE, ctx_cell),
        *quota_cells,
        (GREEN, lambda: f"{branch} {changes}".strip()),
    ]
    row = [(text, color) for color, build in cells if (text := build())]

    out = table([row], frame)
    banner = not_main_banner(dwidth(ANSI.sub("", out.split("\n", 1)[0])))
    print(f"{banner}\n{out}" if banner else out)

    # ponytail: graft's own statusline (graph size / stale count) as one extra
    # line under the table, only in repos where `graft init` wired it.
    proj = (ws.get("project_dir") if isinstance(ws, dict) else None) or cwd
    graft = Path(proj) / ".claude" / "helpers" / "graft-statusline.cjs"
    if graft.exists():
        line = run(["node", str(graft)], raw, cwd=proj)
        if line:
            print(line)


if __name__ == "__main__":
    main()
