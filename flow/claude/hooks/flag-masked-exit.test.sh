#!/usr/bin/env bash
# Contract test for flag-masked-exit.sh (#2135): a seam, a job-run or another
# gate command whose exit status a pipe to tail/grep, or a trailing command,
# replaces gets a flag in additionalContext; the hook never blocks and flags
# every time, not once per session.
# Run: bash flow/claude/hooks/flag-masked-exit.test.sh
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=teach-testlib.sh
. "$here/teach-testlib.sh"
hook="$here/flag-masked-exit.sh"

pipe=("replaces the command's exit status" "set -o pipefail")
trail=("trailing command" "exit status")

# The reported incidents.
expect_has "incident: job-run seam piped to tail, then uptime" \
  "$(context "$hook" s1 "job-run --name spec-2010-baseline -- env TESTS_JOBS=4 bash tests/all.sh 2>&1 | tail -15; uptime")" "${pipe[@]}" "${trail[@]}"
expect_has "flags every time, not once per session" \
  "$(context "$hook" s1 "bash tests/all.sh 2>&1 | tail -5")" "${pipe[@]}"
expect_has "plain seam piped to grep" "$(context "$hook" s2 "bash tests/all.sh | grep -c FAIL")" "${pipe[@]}"
expect_has "pr_settle piped to tail" \
  "$(context "$hook" s2 "python3 ~/.agents/skills/implement/pr_settle.py 12 --repo a/b --merge 2>&1 | tail -3")" "${pipe[@]}"
expect_has "pre-report-gate piped to head" \
  "$(context "$hook" s2 "bash ~/.agents/skills/implement/pre-report-gate.sh abc123 | head -20")" "${pipe[@]}"
expect_has "pytest piped to tail" "$(context "$hook" s2 "uv run pytest -q 2>&1 | tail -20")" "${pipe[@]}"
expect_has "npm test piped to grep" "$(context "$hook" s2 "npm test | grep -v ok")" "${pipe[@]}"
expect_has "a .test.sh suite piped to tee" "$(context "$hook" s2 "bash flow/install.test.sh 2>&1 | tee out.log")" "${pipe[@]}"
expect_has "gate with env prefix and cd, piped" \
  "$(context "$hook" s2 "cd /repo && TESTS_JOBS=4 bash tests/all.sh | tail -3")" "${pipe[@]}"
expect_has "gate on its own line, piped, in a multi-line command" \
  "$(context "$hook" s2 "cd /repo
bash tests/all.sh 2>&1 | tail -3")" "${pipe[@]}"

# A trailing command replaces the exit status with its own.
got=$(context "$hook" s3 "bash tests/all.sh; uptime")
expect_has "trailing ; command after a seam" "$got" "${trail[@]}"
expect_lacks "a trailing command alone is not a pipe flag" "$got" "set -o pipefail"
expect_has "trailing command on the next line" "$(context "$hook" s3 "bash tests/all.sh
uptime")" "${trail[@]}"
expect_has "job-run then ; echo" "$(context "$hook" s3 "job-run --name x -- bash tests/all.sh; echo done")" "${trail[@]}"

# Commands that keep the status.
expect_none "seam alone" "$(context "$hook" s4 "bash tests/all.sh")"
expect_none "seam with 2>&1 redirect only" "$(context "$hook" s4 "bash tests/all.sh 2>&1")"
expect_none "seam chained with &&" "$(context "$hook" s4 "bash tests/all.sh && echo green")"
expect_none "seam then || handler" "$(context "$hook" s4 "bash tests/all.sh || echo red")"
expect_none "set -o pipefail keeps the pipe honest" "$(context "$hook" s4 "set -o pipefail; bash tests/all.sh 2>&1 | tail -5")"
expect_none "set -e makes a trailing command safe" "$(context "$hook" s4 "set -e; bash tests/all.sh; uptime")"
expect_none "trailing command that reads \$?" "$(context "$hook" s4 'bash tests/all.sh; echo "rc=$?"')"
expect_none "gate is the last stage of the pipe" "$(context "$hook" s4 "echo y | bash tests/all.sh")"
expect_none "non-gate command piped to tail" "$(context "$hook" s4 "git log --oneline | tail -5")"
expect_none "gate name as an argument of grep" "$(context "$hook" s4 "grep -n x tests/all.sh | head -3")"
expect_none "gate name in a quoted pattern" "$(context "$hook" s4 "rg 'bash tests/all.sh | tail' docs/")"
expect_none "gate name in a comment" "$(context "$hook" s4 "ls # bash tests/all.sh | tail")"
expect_none "gate name in a heredoc body" "$(context "$hook" s4 "cat > n.md <<'EOF2'
bash tests/all.sh | tail -5
EOF2")"
expect_none "pytest is not pytestfoo" "$(context "$hook" s4 "echo pytestfoo | tail -1")"
expect_none "gate then || then pipe is a handler, not a mask" "$(context "$hook" s4 "bash tests/all.sh || echo red | tail -1")"

# A missing lib is said, never silence.
copy_tree
rm "$tmp/tree/claude/hooks/command-scan-lib.sh"
expect_has "missing lib is reported" \
  "$(context "$tmp/tree/claude/hooks/flag-masked-exit.sh" l1 "bash tests/all.sh | tail")" "command-scan-lib.sh is missing"

finish
