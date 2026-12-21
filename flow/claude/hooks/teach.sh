#!/bin/bash
# Teaching hook (PreToolUse, Bash), three triggers, each once per session:
#  - `gh pr view` / `gh pr checks`, the reads before a merge, answer with
#    ../OPERATIONS.md § Merge preconditions;
#  - a process search (`ps`, `pgrep`, `pidof`) usually comes just before a
#    kill, so it answers with ../SHELL-SAFETY.md § Killing a process;
#  - the first `zed` call, or the first call of an image opener (`wslview` and
#    its kin), answers with ../VISUAL-INSPECTION.md § Showing me a file, the
#    first `shot-scraper` call with § Reading a rendered page yourself, so
#    the calls after it follow the section.
# Shared mechanics: teach-lib.sh.

# shellcheck source=teach-lib.sh
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/teach-lib.sh" 2>/dev/null || {
  printf '%s\n' '{"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": "Teaching hook error: teach-lib.sh is missing beside teach.sh, so it cannot teach."}}'
  exit 0
}

if runs ps || runs pgrep || runs pidof; then
  teach SHELL-SAFETY.md "Killing a process" "a process search usually precedes a kill"
fi
# The openers that put a file or an image in front of Chris; one section, one
# key, so the first of them in a session spends it for all.
for opener in zed wslview xdg-open explorer.exe eog feh mspaint.exe; do
  if runs "$opener"; then
    teach VISUAL-INSPECTION.md "Showing me a file" "\`$opener\` opens a file for Chris"
    break
  fi
done
# `cmd.exe /c start <file>` opens it in the Windows default viewer.
if runs cmd.exe /c start; then
  teach VISUAL-INSPECTION.md "Showing me a file" "\`cmd.exe /c start\` opens a file for Chris"
fi
if runs shot-scraper; then
  teach VISUAL-INSPECTION.md "Reading a rendered page yourself" "\`shot-scraper\` reads a rendered page"
fi
if runs gh pr view || runs gh pr checks; then
  teach OPERATIONS.md "Merge preconditions" "\`gh pr view\` and \`gh pr checks\` are the reads before a merge"
fi
teach_emit
