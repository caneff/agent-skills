#!/usr/bin/env bash
# Contract test for flag-masked-exit.sh (#2135): a seam, a job-run or another
# gate command whose exit status a pipe to tail/grep, or a trailing command,
# replaces is denied, every time, not once per session (#2628). A pipe under
# pipefail and a call reading PIPESTATUS are allowed.
# Run: bash flow/claude/hooks/flag-masked-exit.test.sh
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=teach-testlib.sh
. "$here/teach-testlib.sh"
hook="$here/flag-masked-exit.sh"
# A session may export the pipefail switch (#3120) and a BASH_ENV script.
# Every case that wants either sets it on its own call, so none leaks in
# from the caller (#3200).
unset FLAG_MASKED_EXIT_TRUST_BASH_ENV BASH_ENV

# rawout <hook> <session id> <command> -> the hook's whole stdout. A hook that
# exits non-zero or writes to stderr is a failure of its own, so a crash never
# reads as "allowed".
rawout() {
  local hook=$1 session=$2 cmd=$3 out rc
  printf '%s' "$cmd" \
    | jq -Rs --arg s "$session" --arg cwd "$tmp" \
        '{session_id:$s,cwd:$cwd,hook_event_name:"PreToolUse",tool_name:"Bash",tool_input:{command:.}}' > "$tmp/stdin.json"
  out=$(bash "$hook" < "$tmp/stdin.json" 2>"$tmp/stderr"); rc=$?
  if [ "$rc" != 0 ] || [ -s "$tmp/stderr" ]; then
    context_fail "$hook exited $rc on '${cmd:0:200}': $(head -c 300 "$tmp/stderr")"; return
  fi
  printf '%s' "$out"
}
# denial <hook> <session id> <command> -> the permissionDecisionReason when the
# hook denies the call, nothing when it does not.
denial() {
  rawout "$@" | jq -r 'select(.hookSpecificOutput.permissionDecision == "deny") | .hookSpecificOutput.permissionDecisionReason'
}

pipe=("replaces the command's exit status" "set -o pipefail")
trail=("trailing command" "exit status")

# The reported incidents.
expect_has "incident: job-run seam piped to tail, then uptime" \
  "$(denial "$hook" s1 "job-run --name spec-2010-baseline -- env TESTS_JOBS=4 bash tests/all.sh 2>&1 | tail -15; uptime")" "${pipe[@]}" "${trail[@]}"
expect_has "flags every time, not once per session" \
  "$(denial "$hook" s1 "bash tests/all.sh 2>&1 | tail -5")" "${pipe[@]}"
expect_has "plain seam piped to grep" "$(denial "$hook" s2 "bash tests/all.sh | grep -c FAIL")" "${pipe[@]}"
expect_has "pr_settle piped to tail" \
  "$(denial "$hook" s2 "python3 ~/.agents/skills/implement/pr_settle.py 12 --repo a/b --merge 2>&1 | tail -3")" "${pipe[@]}"
expect_has "pre-report-gate piped to head" \
  "$(denial "$hook" s2 "bash ~/.agents/skills/implement/pre-report-gate.sh abc123 | head -20")" "${pipe[@]}"
expect_has "pytest piped to tail" "$(denial "$hook" s2 "uv run pytest -q 2>&1 | tail -20")" "${pipe[@]}"
expect_has "npm test piped to grep" "$(denial "$hook" s2 "npm test | grep -v ok")" "${pipe[@]}"
expect_has "a .test.sh suite piped to tee" "$(denial "$hook" s2 "bash flow/install.test.sh 2>&1 | tee out.log")" "${pipe[@]}"
expect_has "gate with env prefix and cd, piped" \
  "$(denial "$hook" s2 "cd /repo && TESTS_JOBS=4 bash tests/all.sh | tail -3")" "${pipe[@]}"
expect_has "gate on its own line, piped, in a multi-line command" \
  "$(denial "$hook" s2 "cd /repo
bash tests/all.sh 2>&1 | tail -3")" "${pipe[@]}"

# A trailing command replaces the exit status with its own.
got=$(denial "$hook" s3 "bash tests/all.sh; uptime")
expect_has "trailing ; command after a seam" "$got" "${trail[@]}"
expect_lacks "a trailing command alone is not a pipe flag" "$got" "set -o pipefail"
expect_has "trailing command on the next line" "$(denial "$hook" s3 "bash tests/all.sh
uptime")" "${trail[@]}"
expect_has "job-run then ; echo" "$(denial "$hook" s3 "job-run --name x -- bash tests/all.sh; echo done")" "${trail[@]}"
expect_none "job-run --help piped to grep is a read, not a gate" "$(rawout "$hook" s3 "job-run --help | grep -- --stop")"
expect_none "job-run --stop then ; echo is a read, not a gate" "$(rawout "$hook" s3 "job-run --stop board; echo done")"
expect_none "job-run --list always exits 0, so a pipe into grep is a read" "$(rawout "$hook" s3 "job-run --list --session | grep seam")"
# `--status` prints its state on line 1 and exits 0 or 10, never with the job's
# code, so a trailing command or a head/tail hides nothing (#3091, C2); a grep
# or a cut can drop that line, and `--wait` exits with the job's code.
expect_none "job-run --status piped to head is a read" "$(rawout "$hook" s3 "job-run --status seam 2>&1 | head -3")"
expect_none "job-run --status piped to tail is a read" "$(rawout "$hook" s3 "job-run --status seam | tail -1")"
expect_none "job-run --status then a trailing command is a read" \
  "$(rawout "$hook" s3 "job-run --status seam-2988; tail -3 ~/.cache/agent-jobs/seam-2988/progress")"
expect_none "job-run --status, a trailing command and git status are a read" \
  "$(rawout "$hook" s3 "cd /repo; job-run --status seam; git rev-parse HEAD; git status --porcelain")"
expect_has "job-run --status piped to grep can drop the rc line, so it masks" \
  "$(denial "$hook" s3 "job-run --status seam | grep -E 'FAIL|passed'")" "${pipe[@]}"
expect_has "job-run --status piped to cut masks" "$(denial "$hook" s3 "job-run --status seam | cut -c1-40")" "${pipe[@]}"
expect_has "job-run --wait piped to tail stays a gate" "$(denial "$hook" s3 "job-run --wait seam | tail -3")" "${pipe[@]}"
expect_has "job-run --wait then a trailing command stays a gate" "$(denial "$hook" s3 "job-run --wait seam; echo done")" "${trail[@]}"
expect_has "a --status in a chain with a seam: the seam is still the gate" \
  "$(denial "$hook" s3 "job-run --status seam; bash tests/all.sh; uptime")" "${trail[@]}"

# The job-wake mod inserts `--agent '<id>'` after `job-run` in a subagent's call
# (#3091, R3): the subcommand is read past it, and `--list` is a read.
expect_none "--agent '<id>' --help piped to head is a read" "$(rawout "$hook" s3 "job-run --agent 'a1' --help 2>&1 | head -3")"
expect_none "--agent '<id>' --stop then a trailing command is a read" "$(rawout "$hook" s3 "job-run --agent 'a1' --stop x; echo done")"
expect_none "--agent=<id> --list piped to head is a read" "$(rawout "$hook" s3 "job-run --agent=a1 --list 2>/dev/null | head -20")"
expect_none "--agent <id> (unquoted) --help is a read" "$(rawout "$hook" s3 "job-run --agent a1 --help | grep -i stop")"
expect_none "--list is a read" "$(rawout "$hook" s3 "job-run --list 2>/dev/null | head -20")"
expect_has "--agent '<id>' then a run is still a gate" \
  "$(denial "$hook" s3 "job-run --agent 'a1' --name x -- bash tests/all.sh | tail -3")" "${pipe[@]}"
expect_has "--agent '<id>' --wait stays a gate" "$(denial "$hook" s3 "job-run --agent 'a1' --wait seam | head -3")" "${pipe[@]}"

# C1 (#3091): the BASH_ENV script sets pipefail, and behind its switch the
# hook passes a gate pipe in the call itself. Off, the pipe is denied as before.
printf 'case $- in\n  *i*) ;;\n  *) [ "${0##*/}" != bash ] || set -o pipefail ;;\nesac\n' > "$tmp/be-pipefail.sh"
printf '# set -o pipefail\ntrue\n' > "$tmp/be-commented.sh"
printf 'true\n' > "$tmp/be-none.sh"
expect_has "BASH_ENV sets pipefail, switch off: the pipe is denied" \
  "$(BASH_ENV="$tmp/be-pipefail.sh" denial "$hook" c1 "uv run pytest -q 2>&1 | tail -5")" "${pipe[@]}"
expect_none "BASH_ENV sets pipefail, switch on: the pipe passes" \
  "$(FLAG_MASKED_EXIT_TRUST_BASH_ENV=1 BASH_ENV="$tmp/be-pipefail.sh" rawout "$hook" c1 "uv run pytest -q 2>&1 | tail -5")"
expect_has "switch on, BASH_ENV without pipefail: denied" \
  "$(FLAG_MASKED_EXIT_TRUST_BASH_ENV=1 BASH_ENV="$tmp/be-none.sh" denial "$hook" c1 "uv run pytest -q 2>&1 | tail -5")" "${pipe[@]}"
expect_has "switch on, a commented-out pipefail: denied" \
  "$(FLAG_MASKED_EXIT_TRUST_BASH_ENV=1 BASH_ENV="$tmp/be-commented.sh" denial "$hook" c1 "uv run pytest -q 2>&1 | tail -5")" "${pipe[@]}"
expect_has "switch on, BASH_ENV unreadable: denied" \
  "$(FLAG_MASKED_EXIT_TRUST_BASH_ENV=1 BASH_ENV="$tmp/nosuch.sh" denial "$hook" c1 "uv run pytest -q 2>&1 | tail -5")" "${pipe[@]}"
got=$(FLAG_MASKED_EXIT_TRUST_BASH_ENV=1 BASH_ENV="$tmp/be-pipefail.sh" denial "$hook" c1 "uv run pytest -q 2>&1 | tail -5; uptime")
expect_has "switch on: a trailing command is still denied" "$got" "${trail[@]}"
expect_lacks "switch on: the pipe is not what it is denied for" "$got" "set -o pipefail"
expect_has "switch on: a sh -c script gets no relaxation (sh reads no BASH_ENV)" \
  "$(FLAG_MASKED_EXIT_TRUST_BASH_ENV=1 BASH_ENV="$tmp/be-pipefail.sh" denial "$hook" c1 "sh -c 'pytest | tail -5'")" "${pipe[@]}"

# The settings' own switch (#3120), run against this tree's own BASH_ENV script.
sw=$(jq -r '.env.FLAG_MASKED_EXIT_TRUST_BASH_ENV' "$here/../settings.json")
be="$here/../../bin/wsl-interop-repoint.sh" # this tree's script, not settings.json's primary-checkout path
expect_has "settings.json env turns the switch on" "switch=$sw" "switch=1"
expect_none "settings env: a gate pipe passes" \
  "$(FLAG_MASKED_EXIT_TRUST_BASH_ENV="$sw" BASH_ENV="$be" rawout "$hook" c2 "uv run pytest -q 2>&1 | tail -5")"
expect_has "settings env: a trailing command is denied" \
  "$(FLAG_MASKED_EXIT_TRUST_BASH_ENV="$sw" BASH_ENV="$be" denial "$hook" c2 "uv run pytest -q 2>&1 | tail -5; uptime")" "${trail[@]}"

# Shapes the first cut missed (review round 1): grouping, `|&`, chains, wrappers.
expect_has "subshell around the gate, piped" "$(denial "$hook" g1 "(cd repo && bash tests/all.sh) 2>&1 | tail -20")" "${pipe[@]}"
expect_has "subshell holding the whole pipe" "$(denial "$hook" g1 "cd repo && (bash tests/all.sh 2>&1 | tail -20)")" "${pipe[@]}"
expect_has "brace group around the gate, piped" "$(denial "$hook" g1 "{ bash tests/all.sh; } 2>&1 | tail -5")" "${pipe[@]}"
expect_has "|& into tail" "$(denial "$hook" g1 "bash tests/all.sh |& tail -5")" "${pipe[@]}"
expect_has "masker behind timeout N" "$(denial "$hook" g1 "bash tests/all.sh | timeout 5 tail -3")" "${pipe[@]}"
expect_has "gate under nice -n" "$(denial "$hook" g1 "nice -n 10 bash tests/all.sh | tail -3")" "${pipe[@]}"
expect_has "gate under timeout N" "$(denial "$hook" g1 "timeout 600 bash tests/all.sh | tail -3")" "${pipe[@]}"
expect_has "gate under stdbuf -oL" "$(denial "$hook" g1 "stdbuf -oL bash tests/all.sh | tail -3")" "${pipe[@]}"
expect_has "gate under env -u NAME" "$(denial "$hook" g1 "env -u FOO bash tests/all.sh | tail -3")" "${pipe[@]}"
expect_has "masker behind stdbuf" "$(denial "$hook" g1 "bash tests/all.sh | stdbuf -o0 tail -3")" "${pipe[@]}"
expect_has "masker behind env -u NAME" "$(denial "$hook" g1 "bash tests/all.sh | env -u FOO tail -3")" "${pipe[@]}"
expect_has "bash -u keeps the gate word" "$(denial "$hook" g1 "bash -u tests/all.sh | tail -3")" "${pipe[@]}"
expect_has "python3 -u keeps the gate word" "$(denial "$hook" g1 "python3 -u tests/run.test.sh | tail -3")" "${pipe[@]}"
expect_has "make -C sub test" "$(denial "$hook" g1 "make -C sub test | tail -3")" "${pipe[@]}"
expect_has "just check-full" "$(denial "$hook" g1 "just check-full | tail -3")" "${pipe[@]}"
expect_has "cargo test" "$(denial "$hook" g1 "cargo test 2>&1 | tail -3")" "${pipe[@]}"
expect_has "go test" "$(denial "$hook" g1 "go test ./... | grep -v ok")" "${pipe[@]}"
expect_has "pants test" "$(denial "$hook" g1 "pants test :: | tail -3")" "${pipe[@]}"
expect_has "vitest" "$(denial "$hook" g1 "npx vitest run | tail -3")" "${pipe[@]}"
expect_has "yarn run test" "$(denial "$hook" g1 "yarn run test | tail -3")" "${pipe[@]}"
expect_has "gate, && handler, then ; command" "$(denial "$hook" g1 "bash tests/all.sh && echo ok; uptime")" "${trail[@]}"
expect_has "pipe line ending in a backslash" "$(denial "$hook" g1 "bash tests/all.sh 2>&1 | \
  tail -3")" "${pipe[@]}"
expect_has "gate continued over a backslash line" "$(denial "$hook" g1 "bash \
  tests/all.sh | tail -3")" "${pipe[@]}"
expect_has "line ending in &&" "$(denial "$hook" g1 "cd repo &&
bash tests/all.sh | tail -3")" "${pipe[@]}"
expect_has "line ending in ||" "$(denial "$hook" g1 "false ||
bash tests/all.sh | tail -3")" "${pipe[@]}"
expect_has "line ending in |" "$(denial "$hook" g1 "bash tests/all.sh |
tail -3")" "${pipe[@]}"
expect_has "pipefail named only as an argument" "$(denial "$hook" g1 "grep -q pipefail x; bash tests/all.sh | tail")" "${pipe[@]}"
expect_has "set +o pipefail turns nothing on" "$(denial "$hook" g1 "set +o pipefail; bash tests/all.sh | tail")" "${pipe[@]}"
expect_has "a commented set -o pipefail is not set" "$(denial "$hook" g1 "bash tests/all.sh | tail # set -o pipefail")" "${pipe[@]}"
expect_has "a \$? only in a comment reads nothing" "$(denial "$hook" g1 "bash tests/all.sh; uptime # echo \$?")" "${trail[@]}"

# Commands that keep the status.
expect_none "PIPESTATUS read keeps the pipe honest" "$(rawout "$hook" g2 'bash tests/all.sh | tail -3; echo "${PIPESTATUS[0]}"')"
expect_none "set -euo pipefail" "$(rawout "$hook" g2 "set -euo pipefail; bash tests/all.sh | tail -3")"
expect_none "seam alone" "$(rawout "$hook" s4 "bash tests/all.sh")"
expect_none "seam with 2>&1 redirect only" "$(rawout "$hook" s4 "bash tests/all.sh 2>&1")"
expect_none "seam chained with &&" "$(rawout "$hook" s4 "bash tests/all.sh && echo green")"
expect_none "seam then || handler" "$(rawout "$hook" s4 "bash tests/all.sh || echo red")"
expect_none "set -o pipefail keeps the pipe honest" "$(rawout "$hook" s4 "set -o pipefail; bash tests/all.sh 2>&1 | tail -5")"
expect_none "set -e makes a trailing command safe" "$(rawout "$hook" s4 "set -e; bash tests/all.sh; uptime")"
expect_none "trailing command that reads \$?" "$(rawout "$hook" s4 'bash tests/all.sh; echo "rc=$?"')"
expect_none "gate is the last stage of the pipe" "$(rawout "$hook" s4 "echo y | bash tests/all.sh")"
expect_none "non-gate command piped to tail" "$(rawout "$hook" s4 "git log --oneline | tail -5")"
expect_none "gate name as an argument of grep" "$(rawout "$hook" s4 "grep -n x tests/all.sh | head -3")"
expect_none "gate name in a quoted pattern" "$(rawout "$hook" s4 "rg 'bash tests/all.sh | tail' docs/")"
expect_none "gate name in a comment" "$(rawout "$hook" s4 "ls # bash tests/all.sh | tail")"
expect_none "gate name in a heredoc body" "$(rawout "$hook" s4 "cat > n.md <<'EOF2'
bash tests/all.sh | tail -5
EOF2")"
expect_none "pytest is not pytestfoo" "$(rawout "$hook" s4 "echo pytestfoo | tail -1")"
expect_none "gate then || then pipe is a handler, not a mask" "$(rawout "$hook" s4 "bash tests/all.sh || echo red | tail -1")"

# #2362: the quoted script of `bash -c` is scanned too.
expect_has "incident #2362: exit status echoed into a log inside job-run bash -c" \
  "$(denial "$hook" q1 'job-run --name seam -- bash -c "node live/run-narrowed.mjs ... > log; echo \"exit=\$?\" >> log"')" \
  "${trail[@]}" "run-narrowed.mjs" "inside the \`bash -c\` script"
expect_has "single-quoted script, exit=\$? appended to a log" \
  "$(denial "$hook" q1 "job-run --name seam -- bash -c 'bash tests/all.sh > log 2>&1; echo exit=\$? >> log'")" "${trail[@]}"
expect_has "| tail inside a bare bash -c" "$(denial "$hook" q1 "bash -c 'bash tests/all.sh 2>&1 | tail -5'")" "${pipe[@]}"
expect_has "| tail inside sh -c under job-run, which gets no pipefail" \
  "$(denial "$hook" q1 "job-run --name x -- sh -c 'pytest | tail -5'")" "${pipe[@]}"
expect_none "| tail inside job-run bash -c keeps its status under job-run's pipefail" \
  "$(rawout "$hook" q1 "job-run --name x -- env TESTS_JOBS=4 bash -c 'bash tests/all.sh | tail -5'")"
expect_has "trailing echo inside bash -c" "$(denial "$hook" q1 "bash -lc 'bash tests/all.sh; echo done'")" "${trail[@]}"
# Already flagged before #2362; the ticket names the shape, so it stays pinned.
expect_has "trailing echo after a job-run that can be refused" \
  "$(denial "$hook" q1 "job-run --name x -- bash -c 'sleep 5 &'
echo started")" "${trail[@]}"
expect_has "a nested bash -c" "$(denial "$hook" q1 "bash -c \"bash -c 'pytest; uptime'\"")" "${trail[@]}"
expect_has "script ending exit 0 masks the gate" "$(denial "$hook" q1 "bash -c 'pytest; exit 0'")" "${trail[@]}"
expect_has "bash -c holding a gate, piped outside it" "$(denial "$hook" q1 "bash -c 'bash tests/all.sh' | tail -3")" "${pipe[@]}"
expect_none "script ending exit \$rc keeps the status" \
  "$(rawout "$hook" q2 "job-run --name x -- bash -c 'bash tests/all.sh > log; rc=\$?; echo exit=\$rc >> log; exit \$rc'")"
expect_none "set -e inside the script" "$(rawout "$hook" q2 "bash -c 'set -e; pytest; uptime'")"
expect_none "bash -eo pipefail -c" "$(rawout "$hook" q2 "bash -eo pipefail -c 'pytest | tail; uptime'")"
expect_none "the gate is the script's last status" "$(rawout "$hook" q2 "job-run --name x -- bash -c 'cd repo; bash tests/all.sh'")"
expect_none "a bash -c script with no gate" "$(rawout "$hook" q2 "bash -c 'git log | tail -3; echo test'")"
expect_none "a quoted mention of bash -c is data" "$(rawout "$hook" q2 "rg \"bash -c 'pytest | tail'\" docs/")"

# Review findings on #2362.
expect_none "a gate in one script does not make another bash -c a gate" \
  "$(rawout "$hook" r1 "bash -c 'npm run build'; bash -c 'pytest -q'")"
expect_none "a non-gate bash -c piped, beside a gate one" \
  "$(rawout "$hook" r1 "bash -c 'pytest -q' && bash -c 'git log' | tail -3")"
expect_has "a nested gate script followed by a command" \
  "$(denial "$hook" r1 "bash -c \"bash -c 'pytest'; uptime\"")" "${trail[@]}"
expect_has "the message names the shell that ran" \
  "$(denial "$hook" r1 "sh -c 'pytest; uptime'")" "inside the \`sh -c\` script"
expect_has "echo then exit \$? hands the echo's status on" \
  "$(denial "$hook" r2 "bash -c 'pytest > log; echo \"rc=\$?\" >> log; exit \$?'")" "${trail[@]}"
expect_has "a bare exit after another command masks" "$(denial "$hook" r2 "bash -c 'pytest; uptime; exit'")" "${trail[@]}"
expect_none "exit \$? straight after the gate" "$(rawout "$hook" r2 "bash -c 'pytest; exit \$?'")"
expect_none "exit with a quoted saved status" "$(rawout "$hook" r2 "bash -c 'pytest; rc=\$?; uptime; exit \"\$rc\"'")"
expect_has "env -i in front of bash -c" "$(denial "$hook" r3 "env -i bash -c 'pytest | tail'")" "${pipe[@]}"
expect_has "job-run behind stdbuf adds no pipefail" \
  "$(denial "$hook" r3 "job-run --name x -- stdbuf -oL bash -c 'pytest | tail'")" "${pipe[@]}"
expect_has "job-run behind sudo adds no pipefail" \
  "$(denial "$hook" r3 "job-run --name x -- sudo bash -c 'pytest | tail'")" "${pipe[@]}"
err=$(printf '%s' '{"session_id":"e2","tool_input":{"command":"rg \"bash -c pytest | tail\" docs/"}}' | bash "$hook" 2>&1 >/dev/null)
expect_none "no stderr noise when no script is read" "$err"

# #2628: the denial names the form that works, and the ticket's own example.
redirect=("> out.log 2>&1" "tail out.log")
expect_has "the reason names redirect-then-tail" "$(denial "$hook" d1 "bash tests/all.sh 2>&1 | tail -3")" "${redirect[@]}"
expect_has "pr_settle then ; uptime is denied" "$(denial "$hook" d1 "python3 implement/pr_settle.py 1 --merge; uptime")" "${trail[@]}" "${redirect[@]}"
expect_none "a non-gate piped to tail gets no context either" "$(context "$hook" d2 "ls | tail")"
# A denial is the whole answer: no additionalContext rides beside it.
out=$(rawout "$hook" d3 "bash tests/all.sh | tail")
expect_has "the answer is a deny decision" "$(jq -r '.hookSpecificOutput.permissionDecision' <<< "$out")" "deny"
expect_has "the deny answer names its hook event" "$(jq -r '.hookSpecificOutput.hookEventName' <<< "$out")" "PreToolUse"
expect_none "no additionalContext beside the deny" "$(jq -r '.hookSpecificOutput.additionalContext // empty' <<< "$out")"
# A trailing command too long for an argument list still denies (the reason
# quotes it); a jq that cannot start must not let the masked gate run.
long=$(head -c 140000 /dev/zero | tr '\0' a)
expect_has "an over-long trailing command is still denied" "$(denial "$hook" d4 "bash tests/all.sh | tail; echo $long")" "${pipe[@]}"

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
expect_has "an unreadable -c script's error rides in the deny reason" \
  "$(denial "$tmp/tree/claude/hooks/flag-masked-exit.sh" l4 "bash tests/all.sh | tail; bash -c true")" "${pipe[@]}" "could not read the \`bash -c\` script"
expect_has "an unreadable bash -c script is reported" \
  "$(context "$tmp/tree/claude/hooks/flag-masked-exit.sh" l3 "bash -c 'pytest | tail'")" "could not read the \`bash -c\` script"

copy_tree
rm "$tmp/tree/claude/hooks/teach-lib.sh"
expect_has "this hook's own missing teach-lib.sh message" \
  "$(context "$tmp/tree/claude/hooks/flag-masked-exit.sh" l2 "bash tests/all.sh | tail")" "Flag hook error: teach-lib.sh is missing"

finish
