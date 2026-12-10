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

# Shapes the first cut missed (review round 1): grouping, `|&`, chains, wrappers.
expect_has "subshell around the gate, piped" "$(context "$hook" g1 "(cd repo && bash tests/all.sh) 2>&1 | tail -20")" "${pipe[@]}"
expect_has "subshell holding the whole pipe" "$(context "$hook" g1 "cd repo && (bash tests/all.sh 2>&1 | tail -20)")" "${pipe[@]}"
expect_has "brace group around the gate, piped" "$(context "$hook" g1 "{ bash tests/all.sh; } 2>&1 | tail -5")" "${pipe[@]}"
expect_has "|& into tail" "$(context "$hook" g1 "bash tests/all.sh |& tail -5")" "${pipe[@]}"
expect_has "masker behind timeout N" "$(context "$hook" g1 "bash tests/all.sh | timeout 5 tail -3")" "${pipe[@]}"
expect_has "gate under nice -n" "$(context "$hook" g1 "nice -n 10 bash tests/all.sh | tail -3")" "${pipe[@]}"
expect_has "gate under timeout N" "$(context "$hook" g1 "timeout 600 bash tests/all.sh | tail -3")" "${pipe[@]}"
expect_has "make -C sub test" "$(context "$hook" g1 "make -C sub test | tail -3")" "${pipe[@]}"
expect_has "just check-full" "$(context "$hook" g1 "just check-full | tail -3")" "${pipe[@]}"
expect_has "cargo test" "$(context "$hook" g1 "cargo test 2>&1 | tail -3")" "${pipe[@]}"
expect_has "go test" "$(context "$hook" g1 "go test ./... | grep -v ok")" "${pipe[@]}"
expect_has "pants test" "$(context "$hook" g1 "pants test :: | tail -3")" "${pipe[@]}"
expect_has "vitest" "$(context "$hook" g1 "npx vitest run | tail -3")" "${pipe[@]}"
expect_has "yarn run test" "$(context "$hook" g1 "yarn run test | tail -3")" "${pipe[@]}"
expect_has "gate, && handler, then ; command" "$(context "$hook" g1 "bash tests/all.sh && echo ok; uptime")" "${trail[@]}"
expect_has "pipe line ending in a backslash" "$(context "$hook" g1 "bash tests/all.sh 2>&1 | \
  tail -3")" "${pipe[@]}"
expect_has "gate continued over a backslash line" "$(context "$hook" g1 "bash \
  tests/all.sh | tail -3")" "${pipe[@]}"
expect_has "line ending in &&" "$(context "$hook" g1 "cd repo &&
bash tests/all.sh | tail -3")" "${pipe[@]}"
expect_has "line ending in ||" "$(context "$hook" g1 "false ||
bash tests/all.sh | tail -3")" "${pipe[@]}"
expect_has "line ending in |" "$(context "$hook" g1 "bash tests/all.sh |
tail -3")" "${pipe[@]}"
expect_has "pipefail named only as an argument" "$(context "$hook" g1 "grep -q pipefail x; bash tests/all.sh | tail")" "${pipe[@]}"
expect_has "set +o pipefail turns nothing on" "$(context "$hook" g1 "set +o pipefail; bash tests/all.sh | tail")" "${pipe[@]}"
expect_has "a commented set -o pipefail is not set" "$(context "$hook" g1 "bash tests/all.sh | tail # set -o pipefail")" "${pipe[@]}"
expect_has "a \$? only in a comment reads nothing" "$(context "$hook" g1 "bash tests/all.sh; uptime # echo \$?")" "${trail[@]}"

# Commands that keep the status.
expect_none "PIPESTATUS read keeps the pipe honest" "$(context "$hook" g2 'bash tests/all.sh | tail -3; echo "${PIPESTATUS[0]}"')"
expect_none "set -euo pipefail" "$(context "$hook" g2 "set -euo pipefail; bash tests/all.sh | tail -3")"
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

# #2362: the quoted script of `bash -c` is scanned too.
expect_has "incident #2362: exit status echoed into a log inside job-run bash -c" \
  "$(context "$hook" q1 'job-run --name seam -- bash -c "node live/run-narrowed.mjs ... > log; echo \"exit=\$?\" >> log"')" \
  "${trail[@]}" "run-narrowed.mjs" "inside the \`bash -c\` script"
expect_has "single-quoted script, exit=\$? appended to a log" \
  "$(context "$hook" q1 "job-run --name seam -- bash -c 'bash tests/all.sh > log 2>&1; echo exit=\$? >> log'")" "${trail[@]}"
expect_has "| tail inside a bare bash -c" "$(context "$hook" q1 "bash -c 'bash tests/all.sh 2>&1 | tail -5'")" "${pipe[@]}"
expect_has "| tail inside sh -c under job-run, which gets no pipefail" \
  "$(context "$hook" q1 "job-run --name x -- sh -c 'pytest | tail -5'")" "${pipe[@]}"
expect_none "| tail inside job-run bash -c keeps its status under job-run's pipefail" \
  "$(context "$hook" q1 "job-run --name x -- env TESTS_JOBS=4 bash -c 'bash tests/all.sh | tail -5'")"
expect_has "trailing echo inside bash -c" "$(context "$hook" q1 "bash -lc 'bash tests/all.sh; echo done'")" "${trail[@]}"
# Already flagged before #2362; the ticket names the shape, so it stays pinned.
expect_has "trailing echo after a job-run that can be refused" \
  "$(context "$hook" q1 "job-run --name x -- bash -c 'sleep 5 &'
echo started")" "${trail[@]}"
expect_has "a nested bash -c" "$(context "$hook" q1 "bash -c \"bash -c 'pytest; uptime'\"")" "${trail[@]}"
expect_has "script ending exit 0 masks the gate" "$(context "$hook" q1 "bash -c 'pytest; exit 0'")" "${trail[@]}"
expect_has "bash -c holding a gate, piped outside it" "$(context "$hook" q1 "bash -c 'bash tests/all.sh' | tail -3")" "${pipe[@]}"
expect_none "script ending exit \$rc keeps the status" \
  "$(context "$hook" q2 "job-run --name x -- bash -c 'bash tests/all.sh > log; rc=\$?; echo exit=\$rc >> log; exit \$rc'")"
expect_none "set -e inside the script" "$(context "$hook" q2 "bash -c 'set -e; pytest; uptime'")"
expect_none "bash -eo pipefail -c" "$(context "$hook" q2 "bash -eo pipefail -c 'pytest | tail; uptime'")"
expect_none "the gate is the script's last status" "$(context "$hook" q2 "job-run --name x -- bash -c 'cd repo; bash tests/all.sh'")"
expect_none "a bash -c script with no gate" "$(context "$hook" q2 "bash -c 'git log | tail -3; echo test'")"
expect_none "a quoted mention of bash -c is data" "$(context "$hook" q2 "rg \"bash -c 'pytest | tail'\" docs/")"

# Review findings on #2362.
expect_none "a gate in one script does not make another bash -c a gate" \
  "$(context "$hook" r1 "bash -c 'npm run build'; bash -c 'pytest -q'")"
expect_none "a non-gate bash -c piped, beside a gate one" \
  "$(context "$hook" r1 "bash -c 'pytest -q' && bash -c 'git log' | tail -3")"
expect_has "a nested gate script followed by a command" \
  "$(context "$hook" r1 "bash -c \"bash -c 'pytest'; uptime\"")" "${trail[@]}"
expect_has "the message names the shell that ran" \
  "$(context "$hook" r1 "sh -c 'pytest; uptime'")" "inside the \`sh -c\` script"
expect_has "echo then exit \$? hands the echo's status on" \
  "$(context "$hook" r2 "bash -c 'pytest > log; echo \"rc=\$?\" >> log; exit \$?'")" "${trail[@]}"
expect_has "a bare exit after another command masks" "$(context "$hook" r2 "bash -c 'pytest; uptime; exit'")" "${trail[@]}"
expect_none "exit \$? straight after the gate" "$(context "$hook" r2 "bash -c 'pytest; exit \$?'")"
expect_none "exit with a quoted saved status" "$(context "$hook" r2 "bash -c 'pytest; rc=\$?; uptime; exit \"\$rc\"'")"
expect_has "env -i in front of bash -c" "$(context "$hook" r3 "env -i bash -c 'pytest | tail'")" "${pipe[@]}"
expect_has "job-run behind stdbuf adds no pipefail" \
  "$(context "$hook" r3 "job-run --name x -- stdbuf -oL bash -c 'pytest | tail'")" "${pipe[@]}"
expect_has "job-run behind sudo adds no pipefail" \
  "$(context "$hook" r3 "job-run --name x -- sudo bash -c 'pytest | tail'")" "${pipe[@]}"
err=$(printf '%s' '{"session_id":"e2","tool_input":{"command":"rg \"bash -c pytest | tail\" docs/"}}' | bash "$hook" 2>&1 >/dev/null)
expect_none "no stderr noise when no script is read" "$err"

# A missing lib is said, never silence.
copy_tree
rm "$tmp/tree/claude/hooks/command-scan-lib.sh"
expect_has "missing lib is reported" \
  "$(context "$tmp/tree/claude/hooks/flag-masked-exit.sh" l1 "bash tests/all.sh | tail")" "command-scan-lib.sh is missing"

# The hook runs quietly: a stray shell error on every call would be noise the
# test driver hides (it shows stderr only on a non-zero exit).
err=$(printf '%s' '{"session_id":"e1","tool_input":{"command":"(cd r && bash tests/all.sh) | tail -3; { ls; }"}}' | bash "$hook" 2>&1 >/dev/null)
expect_none "no stderr noise on grouped commands" "$err"

copy_tree
rm -f "$tmp/tree/claude/hooks/block-footguns.py"
expect_has "an unreadable bash -c script is reported" \
  "$(context "$tmp/tree/claude/hooks/flag-masked-exit.sh" l3 "bash -c 'pytest | tail'")" "could not read the \`bash -c\` script"

copy_tree
rm "$tmp/tree/claude/hooks/teach-lib.sh"
expect_has "this hook's own missing teach-lib.sh message" \
  "$(context "$tmp/tree/claude/hooks/flag-masked-exit.sh" l2 "bash tests/all.sh | tail")" "Flag hook error: teach-lib.sh is missing"

finish
