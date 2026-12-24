#!/bin/bash
# SubagentStop hook: hold a silent-stopping subagent worker once (#2907).
# Runs subagent-stop-hold.py beside it, whose docstring is the contract. Every
# failure exits 0, so a stop this hook cannot judge goes through; a crash of the
# judge is appended to ~/.claude/subagent-stop-hold.log, not sent to /dev/null.
py="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/subagent-stop-hold.py"
log="$HOME/.claude/subagent-stop-hold.log"
mkdir -p "${log%/*}" 2>/dev/null
python3 -I "$py" 2>>"$log"
exit 0
