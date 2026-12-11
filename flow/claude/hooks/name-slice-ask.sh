#!/bin/bash
# PreToolUse hook on Bash: name the slice in a subagent's permission prompt
# (#2397). Runs name-slice-ask.py beside it, whose docstring is the contract.
# Registered as `bash <path>` for block-footguns.sh's reason: a missing script
# run by python3 itself exits 2, which blocks every Bash call. Every failure
# here is silent and exits 0, so Claude's own ask still applies.
py="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/name-slice-ask.py"
python3 -I "$py" 2>/dev/null
exit 0
