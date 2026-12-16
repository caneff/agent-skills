#!/usr/bin/env bash
# Contract test for block-dangerous-git.sh's own parts: the command views, the
# scan's cost and a missing sibling. Each check's cases: git-guard-*.test.sh.
# Run: bash flow/claude/hooks/block-dangerous-git.test.sh
set -uo pipefail
# shellcheck source=git-guard-testlib.sh
. "$(dirname "${BASH_SOURCE[0]}")/git-guard-testlib.sh" || exit 1
export STUB_LOGIN=caneff STUB_OWNER=caneff

# A command's length must not decide the guard's cost. A quadratic lexer took
# 2.6 s on 44 KB and 5.9 s on 66 KB (#1423), and the teaching hooks, which share
# it, time out at 5 s. 100 KB of quoted words, comments and escapes, no
# heredoc, one line that names `push` and `checkout` so both segment loops run,
# then a foreign merge, must be blocked on CPU time (user+sys, which a busy box
# running suites in parallel does not inflate) well under that.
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
# run `gh pr merge` and `bash -c`; the scan must still see one command (#1423).
run "foreign merge: bash -c after a quoted backslash-newline blocked" 2 \
  "bash \"\\
\"-c 'gh pr merge 5 --repo someone-else/x'" "BLOCKED"
run "foreign merge: pipe into bash after a quoted backslash-newline blocked" 2 \
  "echo 'gh pr merge 5 --repo someone-else/x' | \"\\
\"bash" "BLOCKED"
# A lexer that cannot run must not read as a command with nothing in it.
mkdir -p "$tmp/noawk"
# Only the lexer's calls (`-v view=...`) fail; the owner scan's awk still runs.
cat > "$tmp/noawk/awk" <<'STUB'
#!/usr/bin/env bash
[ "$1" = "-v" ] && [[ "$2" == view=* ]] && exit 1
exec /usr/bin/awk "$@"
STUB
chmod +x "$tmp/noawk/awk"
stubdir_saved=$stubdir; stubdir="$tmp/noawk:$stubdir"
run "foreign merge blocked when the lexer's awk fails" 2 \
  "bash -c 'gh pr merge 5 --repo someone-else/x'" "BLOCKED"
stubdir=$stubdir_saved
# A command that names no destroyer, merge, checkout or stash runs no lexer
# pass: the quote views cost two awk forks and are read only once a raw gate
# matches (#1566). The stub logs every awk fork the hook makes and leaves its
# answer alone, so the test pins the cost, not the lexer's argument spelling.
mkdir -p "$tmp/countawk"
cat > "$tmp/countawk/awk" <<'STUB'
#!/usr/bin/env bash
echo "awk $*" >> "$AWK_LOG"
exec /usr/bin/awk "$@"
STUB
chmod +x "$tmp/countawk/awk"
export AWK_LOG="$tmp/awk.log"
# awk_forks <command> <want-exit> <want-forks: none|some>
awk_forks() {
  local cmd=$1 want=$2 passes=$3 out rc
  : > "$AWK_LOG"
  out=$(printf '%s' "$cmd" | jq -Rs '{tool_name:"Bash",tool_input:{command:.}}' \
    | (cd "$repo" && PATH="$tmp/countawk:$stubdir:$PATH" bash "$hook") 2>&1)
  rc=$?
  if [ "$rc" != "$want" ]; then
    echo "FAIL: awk count '$cmd' — want exit $want, got $rc"; echo "  out: $out"; fails=1; return
  fi
  if [ "$passes" = none ] && [ -s "$AWK_LOG" ]; then
    echo "FAIL: '$cmd' forked awk ($(wc -l < "$AWK_LOG") times, budget 0)"; fails=1
  elif [ "$passes" = some ] && [ ! -s "$AWK_LOG" ]; then
    echo "FAIL: '$cmd' never forked awk, so the stub counts nothing"; fails=1
  else
    echo "PASS: '$cmd' awk forks: $passes"
  fi
}
for plain in "git status" "ls -la" "git log --oneline -5"; do
  awk_forks "$plain" 0 none
done
# The positive control: a command that reaches a raw gate does lex.
awk_forks "git branch -D x" 2 some
# A whole-tree discard handed to a shell is read as code (#1539): the views
# must be computed for it, not only for a destroyer pattern.
run "discard handed to sh -c blocked" 2 "bash -c \" git checkout -- . \"" "BLOCKED"
run "discard handed to eval blocked" 2 "eval \" git restore . \"" "BLOCKED"
# An inherited memo flag must not switch the lexer off.
out=$(printf '%s' "git branch -D x" | jq -Rs '{tool_name:"Bash",tool_input:{command:.}}' \
      | (cd "$repo" && CMD_VIEWS_DONE=1 PATH="$stubdir:$PATH" bash "$hook") 2>&1)
rc=$?
if [ "$rc" = 2 ]; then echo "PASS: an inherited CMD_VIEWS_DONE does not skip the lexer"
else echo "FAIL: inherited CMD_VIEWS_DONE — want exit 2, got $rc: $out"; fails=1; fi
# The guard reads commands through command-scan-lib.sh and runs its checks from
# the git-guard-*-lib.sh siblings beside its real path. Without any one of them
# it blocks every command rather than letting each one through unscanned.
for missing in command-scan-lib.sh git-guard-destroyers-lib.sh \
    git-guard-ownership-lib.sh git-guard-push-lib.sh; do
  rm -rf "$tmp/nolib"; mkdir -p "$tmp/nolib"
  copy_hooks "$tmp/nolib"
  rm "$tmp/nolib/$missing"
  out=$(printf '%s' "git status" | jq -Rs '{tool_name:"Bash",tool_input:{command:.}}' \
        | (cd "$repo" && PATH="$stubdir:$PATH" bash "$tmp/nolib/block-dangerous-git.sh") 2>&1)
  rc=$?
  if [ "$rc" = 2 ] && [[ "$out" == *"$missing is missing"* ]]; then
    echo "PASS: missing $missing blocks"
  else
    echo "FAIL: missing $missing — want exit 2 naming it, got $rc: $out"; fails=1
  fi
done

# A cd counts only where the shell would run it as a command word (#2847): in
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
for real in "cd /tmp && git push origin main" "true && pushd /tmp && git push origin main" \
    "builtin cd /tmp && git push origin main" "if cd /tmp; then git push origin main; fi" \
    "function f { cd /tmp; }; f && git push origin main" \
    "x=\$(cd /tmp && pwd) && git push origin main" "echo \"\$(cd /tmp)\" && git push origin main" \
    "echo \"\`cd /tmp\`\" && git push origin main" "bash -c \" cd /tmp && git push origin main\"" "eval \" cd /tmp; git push origin main\"" \
    "echo \$'it\\'s' && cd /tmp && git push origin main"; do
  run "push with a second, real cd blocked: $real" 2 "cd $repo && $real" "a cd or pushd"
done
# A reader that cannot run must not read as a command with no cd in it.
# `create`, so the flag reader, which blocks a push on its own, never runs.
run_without_reader "create blocked when the cd reader cannot run" 2 \
  "cd $repo && git commit -m 'see cd notes' && gh pr create --fill" "cannot tell its base"
# A cd right after the quote of text handed to a shell, or in a heredoc fed to
# one, still runs.
for real in "sh -c \"cd /tmp && git push origin main\"" "bash -c 'cd /tmp && git push origin main'" \
    "sh -c \"cd /tmp && gh pr merge 12\"" "bash -c 'cd /tmp && gh pr create --fill'" \
    $'bash <<EOS\ncd /tmp\ngh pr merge 12\nEOS' $'bash <<EOS\ncd /tmp\ngh pr create --fill\nEOS'; do
  run "a cd handed to a shell blocked: $real" 2 "$real" "cannot tell"
done

# Input the guard cannot read is refused, never read as no command (#2858).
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
# A PATH holding the tools the hook needs, and no jq.
mkdir -p "$tmp/nojq"
for tool in cat dirname readlink; do ln -sf "$(command -v "$tool")" "$tmp/nojq/$tool"; done
raw_input "jq absent from PATH blocked" 2 '{"tool_input":{"command":"git status"}}' "$tmp/nojq" \
  "jq is not on PATH"

finish
