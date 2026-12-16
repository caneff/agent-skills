#!/bin/bash
# SubagentStop hook: hold a silent-stopping subagent worker once (#2907).
# Runs subagent-stop-hold.py beside it, whose docstring is the contract. Every
# failure is silent and exits 0, so a stop this hook cannot judge goes through.
py="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/subagent-stop-hold.py"
python3 -I "$py" 2>/dev/null
exit 0
