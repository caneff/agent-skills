#!/usr/bin/env bash
# Contract test for teach.sh: a process search (`ps`, `pgrep`, `pidof`) answers
# with ../SHELL-SAFETY.md § Killing a process; the first `zed` or image-opener
# call with ../VISUAL-INSPECTION.md § Showing me a file, `shot-scraper` with
# § Reading a rendered page yourself; `gh pr view` / `gh pr checks`, the reads
# before a merge, with ../OPERATIONS.md § Merge preconditions. Each once per
# session. Also carries the cases for teach-lib.sh's own failure paths, which
# every teaching hook shares.
# Run: bash flow/claude/hooks/teach.test.sh
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=teach-testlib.sh
. "$here/teach-testlib.sh"
hook="$here/teach.sh"

# --- a process search ---
# The extraction assertion: a sentence from the section body, read off the
# doc's own text, plus the heading the context names as its source.
section=(" § Killing a process" "A kill gets its own Bash call and nothing else.")

got=$(context "$hook" s1 "ps -eo pid,args --no-headers | grep '[z]b[.]py'")
expect_has "extraction: ps returns § Killing a process" "$got" "${section[@]}"
expect_none "second process search in the same session" "$(context "$hook" s1 "pgrep -a python")"
expect_has "extraction: pgrep in a new session" "$(context "$hook" s2 "pgrep -a python")" "${section[@]}"
expect_has "extraction: pidof after a cd" "$(context "$hook" s3 "cd /tmp && pidof node")" "${section[@]}"
# A subagent's call carries its parent's session id; it has its own once.
expect_has "extraction: a subagent of s1 is its own session" \
  "$(RUN_AGENT=a1 context "$hook" s1 "ps aux")" "${section[@]}"

# Shapes a process search takes before a kill.
expect_has "extraction: pgrep as an if condition" "$(context "$hook" k1 "if pgrep -f hunt; then echo up; fi")" "${section[@]}"
expect_has "extraction: ps in a brace group" "$(context "$hook" k2 "{ ps aux; }")" "${section[@]}"
expect_has "extraction: ps under sudo" "$(context "$hook" k3 "sudo ps -ef")" "${section[@]}"
expect_has "extraction: ps in a substitution inside double quotes" "$(context "$hook" k5 'echo "$(ps aux | wc -l)"')" "${section[@]}"
expect_has "extraction: ps after a comment holding an apostrophe" "$(context "$hook" k4 "# don't kill yet
ps -eo pid,args")" "${section[@]}"

expect_none "unrelated command" "$(context "$hook" s4 "git status")"
expect_none "ps as an argument" "$(context "$hook" s4 "echo ps")"
# A separator inside quotes does not start a command.
expect_none "trigger in a grep pattern" "$(context "$hook" s4 "rg 'foo|pgrep -f' docs/")"
expect_none "trigger in a double-quoted pattern" "$(context "$hook" s4 'grep -n "x; ps -eo" SHELL-SAFETY.md')"
expect_none "trigger after a quoted separator" "$(context "$hook" s4 'git commit -m "stop it; ps aux"')"
# Only comment handling keeps this quiet: without it, the `;` would split off
# `ps aux` as a command of its own.
expect_none "trigger in a comment" "$(context "$hook" s4 "ls # x; ps aux")"
expect_none "trigger in a heredoc body" "$(context "$hook" s4 "cat > kill.sh <<'SH'
ps -eo pid,args
SH")"
# A word that only starts with a trigger is a different command.
# The `echo ps` gets the line past the word gate, so the parse has to tell
# `psql` from `ps`.
expect_none "psql is not ps" "$(context "$hook" s4 "psql -c 'select 1'; echo ps")"
expect_has "extraction: s4 still unspent after all that" "$(context "$hook" s4 "ps aux")" "${section[@]}"

# A renamed source heading must say so, never print nothing: empty output
# reads as "nothing to teach" (defect class 1).
copy_tree
sed -i 's/^## Killing a process$/## Stopping a process/' "$tmp/tree/claude/SHELL-SAFETY.md"
got=$(context "$tmp/tree/claude/hooks/teach.sh" s5 "ps aux")
expect_has "renamed heading is reported, not silent" "$got" "no \"## Killing a process\" heading"

# The same for every other way the text can be missing.
printf '## Killing a process\n\n## Editing\n' > "$tmp/tree/claude/SHELL-SAFETY.md"
expect_has "empty section is reported" \
  "$(context "$tmp/tree/claude/hooks/teach.sh" s6 "ps aux")" "has nothing under it"
rm "$tmp/tree/claude/SHELL-SAFETY.md"
expect_has "missing doc is reported" \
  "$(context "$tmp/tree/claude/hooks/teach.sh" s7 "ps aux")" "cannot be read"
rm "$tmp/tree/claude/hooks/command-scan-lib.sh"
expect_has "missing lib is reported" \
  "$(context "$tmp/tree/claude/hooks/teach.sh" s8 "ps aux")" "command-scan-lib.sh is missing"

# A `# ` line inside a code fence is the doc's text, not its next heading.
copy_tree
printf '## Killing a process\n\nBefore.\n```\n# a shell comment\nps -eo pid,args\n```\nAfter the fence.\n\n## Editing\n' \
  > "$tmp/tree/claude/SHELL-SAFETY.md"
expect_has "extraction: a fenced # line does not end the section" \
  "$(context "$tmp/tree/claude/hooks/teach.sh" f1 "ps aux")" "# a shell comment" "After the fence."

# A longer fence is closed only by a run as long and of its own character: the
# ``` line inside a ```` fence is quoted text, so the `# ` line after it is too.
copy_tree
printf '## Killing a process\n\n````\n```\n# quoted heading\n````\nAfter the long fence.\n\n~~~\n```\n# tilde heading\n~~~\nAfter the tilde fence.\n\n```\n```python\n# info heading\n```\nAfter the info fence.\n\n## Editing\n' \
  > "$tmp/tree/claude/SHELL-SAFETY.md"
expect_has "extraction: a shorter or other-character run does not close a fence" \
  "$(context "$tmp/tree/claude/hooks/teach.sh" f2 "ps aux")" "# quoted heading" "After the long fence." "# tilde heading" "After the tilde fence." "# info heading" "After the info fence."

# A missing teach-lib.sh, or no jq, is said too, never silence.
copy_tree
rm "$tmp/tree/claude/hooks/teach-lib.sh"
expect_has "missing teach-lib.sh is reported" \
  "$(context "$tmp/tree/claude/hooks/teach.sh" l1 "ps aux")" "teach-lib.sh is missing"
# A command bigger than the pipe buffer makes the SIGPIPE race
# deterministic (see teach-testlib.sh context): it was 141 under load.
big=$(head -c 300000 /dev/zero | tr '\0' 'x')
expect_has "an error path that ignores a large stdin is still reported" \
  "$(context "$tmp/tree/claude/hooks/teach.sh" l2 "ps aux # $big")" "teach-lib.sh is missing"
nojq="$tmp/nojq"
mkdir -p "$nojq"
for f in /usr/bin/*; do [ "${f##*/}" = jq ] || ln -s "$f" "$nojq/${f##*/}"; done
printf '%s' '{"session_id":"j1","tool_input":{"command":"ps aux"}}' > "$tmp/jq-in.json"
got=$(PATH="$nojq" bash "$hook" 2>&1 < "$tmp/jq-in.json")
if [[ "$got" == *"jq is not on PATH"* ]]; then echo "PASS: missing jq is reported"
else echo "FAIL: missing jq is reported — got: ${got:0:300}"; fails=1; fi


# --- the openers and shot-scraper ---
# The extraction assertions: each heading the context names, plus a sentence
# from that section's body.
showing=(" § Showing me a file" "Open it for me; never print a path and ask me to open it.")
reading=(" § Reading a rendered page yourself" "Bare paths work — it prefixes \`file:\` itself.")

got=$(context "$hook" s1 "zed flow/claude/SHELL-SAFETY.md:12")
expect_has "extraction: zed returns § Showing me a file" "$got" "${showing[@]}"
expect_lacks "zed does not also return § Reading a rendered page yourself" "$got" "${reading[0]}"
expect_none "second zed in the same session" "$(context "$hook" s1 "zed README.md")"
got=$(context "$hook" s1 "shot-scraper accessibility report.html")
expect_has "extraction: shot-scraper returns § Reading a rendered page yourself" "$got" "${reading[@]}"
expect_none "second shot-scraper in the same session" "$(context "$hook" s1 "shot-scraper report.html -o a.png")"
expect_has "extraction: both triggers in one command, new session" \
  "$(context "$hook" s2 "shot-scraper page.html -o p.png && zed p.png")" "${showing[@]}" "${reading[@]}"

# The image openers share § Showing me a file with zed, once per session across
# all of them.
for opener in "wslview sheet-2.png" "xdg-open sheet.png" "explorer.exe sheet.png" "eog sheet.png" "feh sheet.png" "mspaint.exe sheet.png" "/mnt/c/Windows/explorer.exe sheet.png" "/usr/bin/xdg-open sheet.png" "cmd.exe /c start sheet.png"; do
  sid="open-$(printf %s "${opener%% *}" | tr -c 'A-Za-z0-9' _)"
  expect_has "extraction: ${opener%% *} returns § Showing me a file" \
    "$(context "$hook" "$sid" "$opener")" "${showing[@]}"
  expect_none "second ${opener%% *} in the same session" "$(context "$hook" "$sid" "$opener")"
done
# Two openers in one command, new session: the section appears once (the loop's break).
got=$(context "$hook" s7 "zed a.png && wslview b.png")
expect_has "two openers in one command return the section" "$got" "${showing[@]}"
[ "$(printf '%s' "$got" | grep -c 'Reference text from')" = 1 ] \
  || { echo "FAIL: two openers in one command showed the section more than once" >&2; fails=1; }
expect_none "zed after wslview in the same session" "$(context "$hook" open-wslview "zed README.md")"
expect_has "wslview in a pipeline after a guard" "$(context "$hook" s5 "ls sheet.png && wslview sheet.png")" "${showing[@]}"
expect_none "path-prefixed opener as an argument" "$(context "$hook" s6 "which /usr/bin/xdg-open")"
expect_none "opener as an argument" "$(context "$hook" s6 "which wslview")"
expect_none "opener in a grep pattern" "$(context "$hook" s6 "rg 'wslview' docs/")"

expect_none "unrelated command" "$(context "$hook" s3 "ls -la")"
expect_none "trigger in a grep pattern" "$(context "$hook" s3 "rg 'x; shot-scraper' docs/")"
expect_none "trigger in a heredoc body" "$(context "$hook" s3 "cat > open.sh <<'SH'
zed notes.md
SH")"
expect_none "trigger as an argument" "$(context "$hook" s3 "which zed")"

copy_tree
sed -i 's/^## Reading a rendered page yourself$/## Reading a page/' "$tmp/tree/claude/VISUAL-INSPECTION.md"
got=$(context "$tmp/tree/claude/hooks/teach.sh" s4 "shot-scraper page.html")
expect_has "renamed heading is reported, not silent" "$got" "Reading a rendered page yourself" "not found"


# --- gh pr view / checks ---
section=(" § Merge preconditions" "with \`--repo owner/name\`, and runs only after \`gh pr view\` shows the PR")

got=$(context "$hook" s1 "gh pr view 1412 --repo caneff/agent-skills --json isDraft,mergeStateStatus")
expect_has "extraction: gh pr view returns § Merge preconditions" "$got" "${section[@]}"
expect_none "gh pr checks in the same session" "$(context "$hook" s1 "gh pr checks 1412")"
expect_has "extraction: gh pr checks in a new session" "$(context "$hook" s2 "gh pr checks 1412 --watch")" "${section[@]}"

expect_none "unrelated gh command" "$(context "$hook" s3 "gh pr list --state open")"
expect_none "gh issue view is not gh pr view" "$(context "$hook" s3 "gh issue view 12")"
expect_none "trigger in a grep pattern" "$(context "$hook" s3 "grep -rn 'x; gh pr view' implement/")"
expect_none "trigger in a heredoc body" "$(context "$hook" s3 "cat > notes.md <<'EOF2'
gh pr view 12
EOF2")"

copy_tree
sed -i 's/^## Merge preconditions$/## Merging/' "$tmp/tree/claude/OPERATIONS.md"
got=$(context "$tmp/tree/claude/hooks/teach.sh" s4 "gh pr view 12")
expect_has "renamed heading is reported, not silent" "$got" "Merge preconditions" "not found"


finish
