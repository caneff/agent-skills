#!/usr/bin/env python3
# Emits abbreviated thinking effort for ccstatusline, wrapped in parens: e.g. "(M)".
# Source order: stdin effort.level -> stdin model.effort (agy) ->
# ~/.claude/settings.json effortLevel (skipped for product == "antigravity").
import json
import sys
from pathlib import Path

ABBR = {"low": "L", "medium": "M", "high": "H", "xhigh": "XH", "max": "MAX"}


def get_level():
    try:
        data = json.load(sys.stdin)
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    effort = data.get("effort")
    lvl = effort.get("level") if isinstance(effort, dict) else None
    if isinstance(lvl, str) and lvl:
        return lvl
    model = data.get("model")
    lvl = model.get("effort") if isinstance(model, dict) else None
    if isinstance(lvl, str) and lvl:
        return lvl
    if data.get("product") == "antigravity":
        return None
    try:
        p = Path("~/.claude/settings.json").expanduser()
        with p.open() as f:
            lvl = json.load(f).get("effortLevel")
            return lvl if isinstance(lvl, str) and lvl else None
    except (OSError, ValueError, AttributeError):
        return None


def main():
    lvl = (get_level() or "").lower()
    if lvl:
        sys.stdout.write("(" + ABBR.get(lvl, lvl + "?") + ")")


if __name__ == "__main__":
    main()
