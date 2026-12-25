#!/bin/bash
# Runs name-slice-ask.py beside it, whose docstring is the contract. Registered
# as `bash <path>` for block-footguns.sh's reason. Every failure here is silent
# and exits 0, so Claude's own ask still applies.
py="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/name-slice-ask.py"
python3 -I "$py" 2>/dev/null
exit 0
