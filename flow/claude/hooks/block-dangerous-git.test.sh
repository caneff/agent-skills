#!/usr/bin/env bash
set -uo pipefail
# shellcheck source=git-guard-testlib.sh
. "$(dirname "${BASH_SOURCE[0]}")/git-guard-testlib.sh" || exit 1
export STUB_LOGIN=caneff STUB_OWNER=caneff

# A command's length must not decide the guard's cost: a quadratic lexer took 2.6 s on
# 44 KB and 5.9 s on 66 KB, and the teaching hooks, which share it, time out at 5 s. The
# 100 KB command names `push` and `checkout` so both segment loops run. Measured as CPU
# time (user+sys), which a busy box running suites in parallel does not inflate.
big=$(awk 'BEGIN { for (i = 0; i < 2500; i++) printf "echo \"a b $i\" '"'"'c d'"'"' x\\ y # note %d\n", i }')
big+=$'\ngit commit -m "do not push yet; checkout notes"\ngh pr merge 5 --repo someone-else/x'
TIMEFORMAT='%U %S'
cpu=$( { time run "foreign merge after a 100 KB command blocked" 2 "$big" "BLOCKED" >/dev/null; } 2>&1 )
if awk -v t="$cpu" 'BEGIN { split(t, p, " "); exit !(p[1] + p[2] < 2.5) }'; then
  echo "PASS: 100 KB command scanned in ${cpu% *}+${cpu#* }s CPU"
else
  echo "FAIL: 100 KB command took '$cpu' s CPU (user sys), want under 2.5s"; fails=1
fi
unset TIMEFORMAT
# A backslash-newline inside double quotes is removed by the shell, so these
# run `gh pr merge` and `bash -c`; the scan must still see one command.
run "foreign merge: bash -c after a quoted backslash-newline blocked" 2 \
  "bash \"\\
\"-c 'gh pr merge 5 --repo someone-else/x'" "BLOCKED"
run "foreign merge: pipe into bash after a quoted backslash-newline blocked" 2 \
  "echo 'gh pr merge 5 --repo someone-else/x' | \"\\
\"bash" "BLOCKED"
# A whole-tree discard handed to a shell is read as code: the views
# must be computed for it, not only for a destroyer pattern.
run "discard handed to sh -c blocked" 2 "bash -c \" git checkout -- . \"" "BLOCKED"
run "discard handed to eval blocked" 2 "eval \" git restore . \"" "BLOCKED"
# A guard file that is missing, or a crash inside it, refuses: never "allowed".
for missing in git_guard.py git_guard_scan.py git_guard_owner.py git_guard_walk.py; do
  rm -rf "$tmp/nolib"; mkdir -p "$tmp/nolib"
  copy_hooks "$tmp/nolib"
  rm "$tmp/nolib/$missing"
  out=$(printf '%s' "git status" | jq -Rs '{tool_name:"Bash",tool_input:{command:.}}' \
        | (cd "$repo" && PATH="$stubdir:$PATH" bash "$tmp/nolib/block-dangerous-git.sh") 2>&1)
  rc=$?
  if [ "$rc" = 2 ] && [[ "$out" == *"could not scan"* ]]; then
    echo "PASS: missing $missing blocks"
  else
    echo "FAIL: missing $missing — want exit 2 naming the scan, got $rc: $out"; fails=1
  fi
done

# A cd counts only where the shell would run it as a command word: in
# quoted text, a comment or a heredoc body it is data.
git -C "$repo" commit -q --allow-empty -m init
run "push after a double-quoted message naming cd allowed" 0 \
  "cd $repo && git commit -q -m \"see cd notes\" && git push origin main"
run "push after a single-quoted message naming cd allowed" 0 \
  "cd $repo && git commit -q -m 'see cd notes' && git push origin main"
run "push after a quoted message naming pushd and no cd allowed" 0 \
  "git commit -q -m 'then pushd there' && git push origin main"
run "push after a cd that is only an argument allowed" 0 \
  "git log --grep cd && git push origin main"
run "create after a quoted title naming cd allowed" 0 \
  "git commit -m 'the cd fix' && gh pr create --fill"
for real in "true && pushd /tmp && git push origin main" \
    "builtin cd /tmp && git push origin main" "if cd /tmp; then git push origin main; fi" \
    "function f { cd /tmp; }; f && git push origin main" \
    "x=\$(cd /tmp && pwd) && git push origin main" "echo \"\$(cd /tmp)\" && git push origin main" \
    "echo \"\`cd /tmp\`\" && git push origin main" "bash -c \" cd /tmp && git push origin main\"" "eval \" cd /tmp; git push origin main\"" \
    "echo \$'it\\'s' && cd /tmp && git push origin main"; do
  run "push with a second, real cd blocked: $real" 2 "cd $repo && $real" "a cd or pushd"
done
# A second cd that is a literal one is read in order: the push is judged
# in the directory it names, which here is no checkout.
run "push after a second literal cd is judged in that directory" 2 \
  "cd $repo && cd /tmp && git push origin main" "does not resolve to a checkout"
# `create`, so the flag reader, which blocks a push on its own, never runs.
run_with_broken_guard "create blocked when the guard cannot run" 2 \
  "cd $repo && git commit -m 'see cd notes' && gh pr create --fill" "could not scan"
for real in "sh -c \"cd /tmp && git push origin main\"" "bash -c 'cd /tmp && git push origin main'" \
    "sh -c \"cd /tmp && gh pr merge 12\"" "bash -c 'cd /tmp && gh pr create --fill'" \
    $'bash <<EOS\ncd /tmp\ngh pr merge 12\nEOS' $'bash <<EOS\ncd /tmp\ngh pr create --fill\nEOS'; do
  run "a cd handed to a shell blocked: $real" 2 "$real" "cannot tell"
done

# A cd hard against the quote of handed text, no blank between, still runs.
# Each line is owned but for the cd, which leaves the session checkout.
make_fork_fixtures
for action in "git push origin master|a cd or pushd" "gh pr merge 12|cannot tell its base" \
    "gh pr create --fill|cannot tell its base"; do
  line="cd $fork && ${action%|*}" why=${action#*|}
  for spelled in "sh -c \"$line\"" "bash -c '$line'" "eval \"$line\"" "echo '$line' | bash"; do
    run "refused: $spelled" 2 "$spelled" "$why"
  done
done

# A heredoc fed to bash is read as the script it is: each rule is probed with
# a command whose dangerous part sits only in such a heredoc.
bash_heredoc() { printf 'bash <<EOS\n%s\nEOS' "$1"; }
declare -A probe=(
  ["dry clean in text handed to a shell"]="git clean -f --dry-run|protected pattern"
  ["forced branch delete"]="git branch -D x|protected pattern"
  ["push after a cd"]="cd /tmp"$'\n'"git push origin main|a cd or pushd"
  ["push after a cd, runs"]="cd /tmp"$'\n'"git push origin main|a cd or pushd"
  ["push after a cd, lead"]="cd /tmp"$'\n'"git push origin main|a cd or pushd"
  ["discard"]="git checkout -- .|discards every uncommitted change"
  ["restore discard"]="git restore .|discards every uncommitted change"
  ["hard reset"]="git reset --hard|protected pattern"
  ["worktree remove"]="git worktree remove --force x|handed to a shell"
  ["gh default"]="gh repo set-default a/b|sets the gh default"
  ["clean flags"]="git clean -df|read from git's flags"
  ["foreign push"]="git push https://github.com/someone-else/x main|you don't own"
  ["merge after a cd"]="cd $fork"$'\n'"gh pr merge 12|a cd beside text handed to a shell"
  ["foreign merge"]="gh pr merge 1 --repo someone-else/x|you don't own"
  ["foreign merge owner"]="gh pr merge 1 --repo someone-else/x|you don't own"
  ["create expansion"]="gh pr create --repo \$r|a shell expansion"
  ["restore text"]="git restore .|discards every uncommitted change"
  ["dry clean"]="git clean -f --dry-run|protected pattern"
  ["-R of another command"]="ls -R someone-else/x; gh pr merge 1|you don't own"
)
for reader in "${!probe[@]}"; do
  run "heredoc reaches $reader" 2 "$(bash_heredoc "${probe[$reader]%|*}")" "${probe[$reader]##*|}"
done

# raw_input <name> <want-exit> <stdin> [<PATH> [<substring of the output>]]
raw_input() {
  local out rc
  out=$(printf '%s' "$3" | (cd "$repo" && PATH="${4:-$stubdir:$PATH}" "$BASH" "$hook") 2>&1); rc=$?
  if [ "$rc" != "$2" ]; then
    echo "FAIL: $1 — want exit $2, got $rc: $out"; fails=1
  elif [ "$2" = 2 ] && [[ "$out" != *"so this guard cannot scan the command."* ]]; then
    echo "FAIL: $1 — not the cannot-scan refusal: $out"; fails=1
  elif [ -n "${5:-}" ] && [[ "$out" != *"$5"* ]]; then
    echo "FAIL: $1 — output missing '$5': $out"; fails=1
  else
    echo "PASS: $1"
  fi
}
raw_input "input that is not JSON blocked" 2 "not json"
raw_input "empty input blocked" 2 ""
raw_input "input with no command blocked" 2 '{}'
raw_input "a null command blocked" 2 '{"tool_input":{"command":null}}'
raw_input "a command that is no string blocked" 2 '{"tool_input":{"command":5}}'
raw_input "an empty command allowed" 0 '{"tool_input":{"command":""}}'
finish
