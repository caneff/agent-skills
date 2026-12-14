#!/usr/bin/env bash
# Contract test for block-footguns.py: synthetic PreToolUse JSON on stdin ->
# exit 0 (allow) or exit 2 + message on stderr (block). Five guards:
#   #1860/#2377 a bare `rg` (no path, stdin not supplied) that the `rg` shell
#         function cannot reach hangs on the harness stdin;
#   #1704 a Python `open(p,'w')` that reads p in the same statement empties p;
#   #1923 a backtick command substitution trips Claude Code's built-in rm check;
#   #2047 mv/install/ln/cp --remove-destination/sed -i/perl -i onto
#         ~/.claude/settings.json replaces its symlink;
#   #2626 `pkill -f` matches the session's own shell and kills it.
# Run: bash flow/claude/hooks/block-footguns.test.sh
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
hook="$here/block-footguns.py"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
fails=0
# The hook allows a bare rg only where its BASH_ENV defines `rg` (#2377). The
# real script goes to the python process alone: exported, every bash this suite
# starts would source it and probe the real WSL sockets.
unset BASH_ENV
real="$here/../../bin/wsl-interop-repoint.sh"

# run <command> -> sets rc and err
run() {
  printf '%s' "$1" | jq -Rs '{tool_name:"Bash",tool_input:{command:.}}' > "$tmp/in.json"
  err=$(BASH_ENV="${HOOK_BASH_ENV-$real}" timeout 10 python3 -I "$hook" < "$tmp/in.json" 2>&1 >"$tmp/out"); rc=$?
}
blocks() { # blocks <name> <command> <substring of the message>
  run "$2"
  if [ "$rc" = 2 ] && [[ "$err" == *"$3"* ]]; then echo "PASS: $1"
  else echo "FAIL: $1 — want exit 2 with '$3', got $rc: $err"; fails=1; fi
}
allows() { # allows <name> <command>
  run "$2"
  if [ "$rc" = 0 ] && [ ! -s "$tmp/out" ] && [ -z "$err" ]; then echo "PASS: $1"
  else echo "FAIL: $1 — want silent exit 0, got $rc: $err $(cat "$tmp/out")"; fails=1; fi
}

# ---- bare rg (#1860) ----
# A plain command word of a bash command reaches the `rg` function (#2377).
allows "rg pattern, no path" 'rg foo'
allows "rg after cd" 'cd /x && rg foo'
allows "rg in a bash -c script" "bash -c 'rg foo'"
allows "rg in a bash -lc script" "bash -lc 'rg foo'"
allows "rg with flags and a value flag, no path" 'rg -n -g "*.py" -A 3 foo'
allows "rg after an assignment" 'FOO=1 rg foo'
allows "rg after shell keywords" 'if ! rg -q foo; then echo no; fi'
allows "rg under time" 'time rg foo'
allows "rg in a subshell" 'echo $(rg foo)'
allows "rg inside a double-quoted dollar-paren" 'echo "$(rg foo)"'
allows "bash -c under another program still reads BASH_ENV" "timeout 5 bash -c 'rg foo'"
allows "bash inside sh still reads BASH_ENV" "sh -c \"bash -c 'rg foo'\""
# Another program starts it, or the shell reads no BASH_ENV.
blocks "xargs rg" 'xargs rg foo' "Pass a path"
blocks "xargs with flags" 'xargs -0 -n 1 rg foo' "Pass a path"
blocks "timeout rg" 'timeout 5 rg foo' "Pass a path"
blocks "env rg" 'env rg foo' "Pass a path"
blocks "command rg" 'command rg foo' "Pass a path"
blocks "nohup rg" 'nohup rg foo' "Pass a path"
blocks "sudo rg" 'sudo rg foo' "Pass a path"
blocks "exec rg" 'exec rg foo' "Pass a path"
blocks "job-run rg" 'job-run --name x -- rg foo' "Pass a path"
blocks "path-qualified rg" '/usr/bin/rg foo' "Pass a path"
blocks "rg under nice -n" 'nice -n 5 rg foo' "Pass a path"
blocks "rg under stdbuf" 'stdbuf -oL rg foo' "Pass a path"
blocks "sh -c rg" "sh -c 'rg foo'" "Pass a path"
blocks "dash -c rg" "dash -c 'rg foo'" "Pass a path"
blocks "zsh -c rg" "zsh -c 'rg foo'" "Pass a path"
blocks "bash -p reads no BASH_ENV" "bash -pc 'rg foo'" "Pass a path"
blocks "bash --posix reads no BASH_ENV" "bash --posix -c 'rg foo'" "Pass a path"
blocks "env -i drops BASH_ENV" "env -i bash -ec 'rg foo'" "Pass a path"
blocks "env -u BASH_ENV drops it" "env -u BASH_ENV bash -c 'rg foo'" "Pass a path"
blocks "an emptied BASH_ENV" "BASH_ENV= bash -c 'rg foo'" "Pass a path"
blocks "sudo drops BASH_ENV" "sudo bash -c 'rg foo'" "Pass a path"
blocks "a lost BASH_ENV stays lost further down" "env -i bash -c \"bash -c 'rg foo'\"" "Pass a path"
blocks "a substitution inside sh -c" "sh -c 'echo \$(rg foo)'" "Pass a path"
blocks "an unset BASH_ENV before bash -c" "unset BASH_ENV; bash -c 'rg foo'" "Pass a path"
blocks "an exported empty BASH_ENV before bash -c" "export BASH_ENV=; bash -c 'rg foo'" "Pass a path"
blocks "a bare BASH_ENV assignment before bash -c" "BASH_ENV=; bash -c 'rg foo'" "Pass a path"
blocks "posix mode by variable reads no BASH_ENV" 'POSIXLY_CORRECT=1 bash -c "rg foo"' "Pass a path"
allows "rg in the shell that unset BASH_ENV still has the function" 'unset BASH_ENV; rg foo'
# The refusal names the cause it found.
blocks "the message names the wrapper" 'timeout 5 rg foo' "\`timeout\` starts it"
blocks "the message names the path" '/usr/bin/rg foo' "a path skips the \`rg\` function"
blocks "the message names the shell" "sh -c 'rg foo'" "its shell reads no BASH_ENV"
blocks "the message names xargs's own stdin" 'xargs rg foo' "xargs reads"
allows "xargs rg fed by a pipe" 'git ls-files | xargs rg foo'
# A harness whose BASH_ENV brings no function (Antigravity) keeps the refusal.
HOOK_BASH_ENV='' blocks "no BASH_ENV, no function" 'rg foo' "defines no \`rg\` function"
HOOK_BASH_ENV=/nonexistent blocks "a missing BASH_ENV script" 'rg foo' "Pass a path"
HOOK_BASH_ENV=/dev/null blocks "a BASH_ENV script without the function" 'rg foo' "Pass a path"
allows "rg with a path" 'rg foo .'
allows "rg with two paths" 'rg foo src tests'
allows "rg -e with a path" 'rg -e foo docs/'
allows "rg after --" 'rg -- foo src'
allows "rg fed by a pipe" 'git diff | rg foo'
allows "rg fed by a pipe, with flags" 'cat x |& rg -n foo'
allows "rg reading a redirect" 'rg foo < file.txt'
allows "rg reading a here-string" 'rg foo <<< "$x"'
allows "rg reading a heredoc" "rg foo <<'EOF'
foo
EOF"
allows "rg --files needs no pattern" 'rg --files'
allows "rg --files -g" "rg --files -g '*.py'"
allows "rg --version" 'rg --version'
allows "rg with glob value and path" "rg -g '!node_modules' foo ."
allows "short cluster whose value is attached" 'rg -A3 foo .'
allows "short cluster ending in a value flag" 'rg -nA 3 foo .'
allows "rg named in a quoted string" "echo 'rg foo'"
allows "rg named in a comment" 'ls # rg foo'
allows "rg as an argument" 'git log --grep rg'
allows "rg in a heredoc body" "cat > notes.md <<'EOF'
rg foo
EOF"
allows "a quoted pattern starting with #" "rg '#define' src/"
allows "rg on the line after a comment, with a path" "# note
rg foo ."

# Findings of the review wave (C2, C5, C6/P3).
allows "rg with a path from a substitution" 'rg -n foo $(git ls-files)'
blocks "rg with a path from backticks hits the backtick guard" 'rg -n foo `git ls-files`' '$(git ls-files)'
blocks "rg inside a substitution, no path" 'echo "x: $(command rg foo)"; echo $(command rg foo | head)' "Pass a path"
blocks "rg inside a backtick substitution, no path" 'echo `command rg foo`' "Pass a path"
# Only comment handling keeps this quiet: the `;` would split off a bare rg.
allows "separator inside a comment" 'ls # x; rg foo'
allows "rg with a path in a bash -c script" "bash -c 'rg foo .'"
allows "timeout rg with a path" 'timeout 30 rg foo .'
# A `<<` inside `$(( ))` is a shift: stripping from it would hide the rg below.
blocks "arithmetic shift is not a heredoc" 'echo $((1<<x))
command rg foo' "Pass a path"

# ---- truncate-then-read open() (#1704) ----
msg="reads it in the same statement"
blocks "write.open(read) one-liner" "python3 -c \"p='a.txt'; open(p,'w').write(open(p).read().replace('a','b'))\"" "$msg"
blocks "same with a literal path" "python3 -c \"open('a.txt', 'w').write(open('a.txt').read().upper())\"" "$msg"
blocks "with-form on one line" "python3 -c \"with open(p,'w') as f: f.write(open(p).read())\"" "$msg"
blocks "with-form, read in the body" "python3 - <<'PY'
with open(p, 'w') as f:
    f.write(open(p).read().replace('a', 'b'))
PY" "$msg"
blocks "mode wb" "python3 -c \"open(p,'wb').write(open(p,'rb').read())\"" "$msg"
blocks "mode keyword" "python3 -c \"open(p, mode='w').write(open(p, encoding='utf-8').read())\"" "$msg"
blocks "escaped quotes inside python -c" 'python3 -c "open(p,\"w\").write(open(p).read())"' "$msg"
blocks "read in a nested call argument" "python3 -c \"open(p,'w').write(fix(open(p).read()))\"" "$msg"
allows "safe form: read into a variable, then write" "python3 -c \"s=open(p).read(); open(p,'w').write(s.replace('a','b'))\""
allows "safe form on two lines" "python3 - <<'PY'
s = open(p).read()
with open(p, 'w') as f:
    f.write(s.replace('a', 'b'))
PY"
allows "read after the write, separate statement" "python3 -c \"open(p,'w').write('x'); print(open(p).read())\""
allows "write one file, read another" "python3 -c \"open(q,'w').write(open(p).read())\""
allows "read in the first argument position, before the open" "python3 -c \"f(open(p).read(), open(p,'w'))\""
allows "append mode is not a truncation" "python3 -c \"open(p,'a').write(open(p).read())\""
allows "with-body after the block ends" "python3 - <<'PY'
with open(p, 'w') as f:
    f.write('x')
print(open(p).read())
PY"
allows "a second write-mode open is not a read" "python3 -c \"open(p,'w').write(open(p,'w').name)\""
# The shape quoted in text, not run as Python (C1, P1).
allows "commit message quoting the shape" "git commit -m \"never open(p,'w').write(open(p).read())\""
allows "issue body quoting the shape" "gh issue comment 5 --body \"open(p,'w').write(open(p).read())\""
allows "notes file quoting the shape" "cat >> notes.md <<'EOF'
open(p,'w').write(open(p).read())
EOF"
blocks "uv run python" "uv run python -c \"open(p,'w').write(open(p).read())\"" "$msg"
allows "read-mode open only" "python3 -c \"print(open(p).read())\""

# ---- backtick command substitution (#1923) ----
bt="backtick"
blocks "the denied elapsed-time line" 'started=$(date +%s); echo secs $((`date +%s`-started))' "$bt"
blocks "rewrite is in the message" 'echo secs $((`date +%s`-started))' '$(date +%s)'
blocks "plain backtick substitution" 'echo `date`' '$(date)'
blocks "backtick inside a bash -c script" "bash -c 'echo \`date\`'" "$bt"
blocks "backtick inside double quotes" 'echo "took `date`"' "$bt"
blocks "the elapsed-time line inside double quotes" 'echo "secs $((`date +%s`-started))"' "$bt"
blocks "backtick in an unquoted heredoc" 'cat <<EOF
`date`
EOF' "$bt"
allows "escaped backtick inside double quotes" 'echo "a \`date\` b"'
allows "backtick in a quoted-delimiter heredoc" "cat <<'EOF'
\`date\`
EOF"
blocks "backtick after a pipe" 'ls | wc -l `echo x`' "$bt"
allows "dollar-paren elapsed time" 'started=$(date +%s); echo secs $(( $(date +%s) - started ))'
allows "backtick in a single-quoted commit message" "git commit -m 'run \`date\` here'"
allows "backtick in a heredoc body" "git commit -F - <<'EOF'
use \`date\` not x
EOF"
allows "backtick in a comment" 'ls # `date`'
allows "dollar-paren beside a single-quoted backtick" "echo \$(date) '\`x\`'"
allows "backtick in a single-quoted gh body" "gh pr comment 5 --body 'the \`rg\` flag'"
allows "escaped backtick" 'echo \`date\`'
allows "single-quoted backtick in a dollar-paren inside double quotes" "gh pr create --body \"\$(printf 'the \`shellcheck\` step')\""
blocks "backtick in a dollar-paren inside double quotes" 'echo "now $(echo `date`)"' "$bt"
blocks "rg after a double-quoted dollar-paren holding a quoted paren" "n=\"\$(grep -c 'def tokenize(' hook.py)\"; command rg close_paren" "Pass a path"
blocks "rg after a double-quoted printf of a lone paren" "echo \"\$(printf '(')\" && command rg foo" "Pass a path"
blocks "rg inside a double-quoted dollar-paren" 'echo "$(command rg foo)"' "Pass a path"
blocks "real backtick after a double-quoted lone paren" "echo \"\$(printf ':(')\" && echo \"it's \`date\`\"" "$bt"
allows "quoted paren in a double-quoted dollar-paren, then a single-quoted backtick" "git commit -m \"\$(printf 'fix: handle :( input')\" && gh pr comment 5 --body 'the \`rg\` flag'"
allows "close paren in an inner double-quoted string" "echo \"\$(printf \"1) a\")\" && gh pr comment 5 --body 'the \`rg\` flag'"
allows "escaped paren in a double-quoted dollar-paren" "echo \"\$(echo \\( )\" '\`x\`'"
allows "numbered list in a double-quoted printf" "gh pr create --body \"\$(printf '1) run \`x\`')\""
# ---- replacing the ~/.claude/settings.json symlink (#2047) ----
# ~/.claude/settings.json is a symlink into flow/claude/; a command whose
# destination is that path replaces the link instead of writing through it.
# The hook reads `~` from $HOME, so these cases run under a HOME of their own.
sj="replaces ~/.claude/settings.json"
real_home="$HOME"
export HOME="$tmp/home"; mkdir -p "$HOME"
H="$HOME/.claude/settings.json"
blocks "mv onto the symlink, ~ form" 'mv /tmp/s.json ~/.claude/settings.json' "$sj"
blocks "mv onto the symlink, \$HOME form" 'mv "$tmp" "$HOME/.claude/settings.json"' "$sj"
blocks "mv onto the symlink, braced HOME" 'mv x ${HOME}/.claude/settings.json' "$sj"
blocks "mv onto the symlink, literal path" "mv x $H" "$sj"
blocks "mv onto the symlink, unnormalized path" "mv x $HOME/.claude/../.claude//settings.json" "$sj"
blocks "mv -f onto the symlink" 'mv -f x ~/.claude/settings.json' "$sj"
blocks "mv -t into .claude" 'mv -t ~/.claude /tmp/settings.json' "$sj"
blocks "mv -t into .claude, trailing-slash operand" 'mv -t ~/.claude /tmp/x/settings.json/' "$sj"
blocks "install onto the symlink" 'install -m 644 x ~/.claude/settings.json' "$sj"
blocks "ln -s onto the symlink" 'ln -s /tmp/s.json ~/.claude/settings.json' "$sj"
blocks "ln -sf onto the symlink" 'ln -sf /tmp/s.json ~/.claude/settings.json' "$sj"
blocks "cp --remove-destination" 'cp --remove-destination x ~/.claude/settings.json' "$sj"
blocks "sed -i on the symlink" "sed -i 's/a/b/' ~/.claude/settings.json" "$sj"
blocks "sed -i.bak on the symlink" "sed -i.bak 's/a/b/' ~/.claude/settings.json" "$sj"
blocks "sed -ni on the symlink" "sed -ni 's/a/b/p' ~/.claude/settings.json" "$sj"
blocks "sed --in-place on the symlink" "sed --in-place 's/a/b/' ~/.claude/settings.json" "$sj"
blocks "perl -pi on the symlink" "perl -pi -e 's/a/b/' ~/.claude/settings.json" "$sj"
blocks "perl -i.bak on the symlink" "perl -i.bak -pe 's/a/b/' ~/.claude/settings.json" "$sj"
blocks "mv after a separator" 'cd x && mv y ~/.claude/settings.json' "$sj"
blocks "mv in a bash -c script" "bash -c 'mv y ~/.claude/settings.json'" "$sj"
blocks "message says to edit in place" 'mv x ~/.claude/settings.json' "in place"
allows "plain cp writes through the link" 'cp /tmp/s.json ~/.claude/settings.json'
allows "cp -f writes through the link" 'cp -f /tmp/s.json ~/.claude/settings.json'
allows "sed -i --follow-symlinks" "sed -i --follow-symlinks 's/a/b/' ~/.claude/settings.json"
allows "sed without -i prints" "sed 's/a/b/' ~/.claude/settings.json"
allows "sed -n reads only" "sed -n '1,5p' ~/.claude/settings.json"
allows "perl without -i reads" "perl -ne 'print' ~/.claude/settings.json"
allows "mv the real file under flow/claude" 'mv x ~/.agents/skills/flow/claude/settings.json'
allows "sed -i the real file under flow/claude" "sed -i 's/a/b/' ~/.agents/skills/flow/claude/settings.json"
allows "mv a file named like it elsewhere" 'mv x ~/other/.claude/settings.json'
allows "mv away from the symlink" 'mv ~/.claude/settings.json /tmp/old.json'
allows "mv a project settings.json" 'mv x .claude/settings.json'
allows "redirect writes through the link" 'echo {} > ~/.claude/settings.json'
allows "cat the symlink" 'cat ~/.claude/settings.json'
allows "mv named in a quoted string" "echo 'mv x ~/.claude/settings.json'"
allows "mv named in a heredoc body" "cat > notes.md <<'EOF'
mv x ~/.claude/settings.json
EOF"
allows "ln -s of another path" 'ln -s /tmp/a ~/.claude/other.json'
# Directory destinations, clustered -t, wrappers (P1, C1, C3).
blocks "mv a settings.json into ~/.claude/" 'mv /tmp/settings.json ~/.claude/' "$sj"
blocks "mv a settings.json into ~/.claude" 'mv /tmp/settings.json ~/.claude' "$sj"
blocks "cp --remove-destination into ~/.claude/" 'cp --remove-destination /tmp/settings.json ~/.claude/' "$sj"
blocks "mv -vt DIR cluster" 'mv -vt ~/.claude /tmp/settings.json' "$sj"
blocks "mv -t attached" 'mv -t$HOME/.claude /tmp/settings.json' "$sj"
blocks "mv under sudo" 'sudo mv x ~/.claude/settings.json' "$sj"
blocks "mv under env" 'FOO=1 env mv x ~/.claude/settings.json' "$sj"
blocks "mv under timeout" 'timeout 5 mv x ~/.claude/settings.json' "$sj"
allows "mv another file into ~/.claude" 'mv /tmp/other.json ~/.claude/'
# A lone operand is a source (C4); a value flag's rest is text, not -i (C2, C5).
allows "ln -s with one operand" 'ln -s ~/.claude/settings.json'
allows "sed -e script containing an i" "sed -es/i/x/ ~/.claude/settings.json"
allows "perl -Mstrict reads" "perl -Mstrict -ne 'print' ~/.claude/settings.json"
allows "perl -I path reads" "perl -I/usr/lib -ne 'print' ~/.claude/settings.json"
export HOME="$real_home"

# ---- pkill -f (#2626) ----
kp="kill <pid>"
blocks "pkill -f" 'pkill -f "zb.py hunt"' "$kp"
blocks "pkill -f names the listing" 'pkill -f foo' "ps -eo pid,args"
blocks "pkill --full" 'pkill --full foo' "$kp"
blocks "pkill -f in a cluster" 'pkill -9f foo' "$kp"
blocks "pkill -f after a signal" 'pkill -TERM -f foo' "$kp"
blocks "pkill -f after a signal ending in a value letter" 'pkill -TTOU -f foo' "$kp"
blocks "pkill -f after the pattern" 'pkill foo -f' "$kp"
blocks "pkill -f after a value flag" 'pkill -u me -f foo' "$kp"
blocks "pkill -f under sudo" 'sudo pkill -f foo' "$kp"
blocks "pkill -f under timeout" 'timeout 5 pkill -f foo' "$kp"
blocks "pkill -f by path" '/usr/bin/pkill -f foo' "$kp"
blocks "pkill -f later in the command" 'cd /x && pkill -f foo; echo done' "$kp"
blocks "pkill -f in bash -c" "bash -c 'pkill -f foo'" "$kp"
blocks "pkill -f in a substitution" 'echo $(pkill -f foo)' "$kp"
blocks "pkill --fu abbreviation" 'pkill --fu foo' "$kp"
# Launchers and their option values (review C1).
for pre in 'sudo -u root' 'sudo -E' 'timeout -s KILL 5' 'setsid' 'watch -n1' 'nice -n 5' \
  'env -u X' 'nohup' 'command' 'exec' 'stdbuf -oL' 'xargs -r' 'job-run --name x --'; do
  blocks "pkill -f behind $pre" "$pre pkill -f foo" "$kp"
done
blocks "pkill -f in a heredoc fed to bash" 'bash <<EOF
pkill -f foo
EOF' "$kp"
blocks "pkill -f split by quotes" "p''kill -f foo" "$kp"
blocks "pkill -f split by a backslash" 'pk\ill -f foo' "$kp"
# pgrep -f kills the same shell when the call also kills (review P1, C2).
blocks "kill of a pgrep -f substitution" 'kill $(pgrep -f foo)' "$kp"
blocks "pgrep -f piped into xargs kill" 'pgrep -f foo | xargs kill' "$kp"
blocks "a loop over pgrep -f that kills" 'for p in $(pgrep -f foo); do kill "$p"; done' "$kp"
allows "kill beside a pgrep without -f" 'kill $(pgrep -x foo)'
allows "kill by PID" 'kill 123'
allows "a launcher running something else" 'timeout 5 grep pkill -f patterns.txt'
allows "the word after a value flag is its value" 'pkill -F -file.pid'
allows "pkill by name" 'pkill foo'
allows "pkill by parent with a signal" 'pkill -TERM -P 123'
allows "pkill -F pidfile" 'pkill -F /run/x.pid'
allows "pkill value flag holding an f" 'pkill -ufred foo'
allows "pkill -f after --" 'pkill -- -f'
allows "pgrep -f kills nothing" 'pgrep -f foo'
allows "pkill -f quoted as text" 'git commit -m "never pkill -f"'
allows "pkill -f in a heredoc body" 'cat > n.md <<EOF
pkill -f foo
EOF'

terminates() { # terminates <name> <command>: the guard answers, whatever its verdict
  run "$2"
  if [ "$rc" = 0 ] || [ "$rc" = 2 ]; then echo "PASS: $1"
  else echo "FAIL: $1 — want an answer, got $rc (124 is a hang): $err"; fails=1; fi
}
terminates "unclosed backtick" 'echo `date'
terminates "unclosed dollar-paren" 'echo $(date'
terminates "unclosed dollar-paren in double quotes" 'echo "$(date'
terminates "unclosed quote in a double-quoted dollar-paren" "echo \"\$(printf 'x)\""

# ---- the guard never fails silently ----
# A tool call with no command is reported, not read as a clean command (S2).
out=$(printf '%s' '{"tool_name":"Bash","tool_input":{}}' | python3 -I "$hook" 2>&1); rc=$?
if [ "$rc" = 0 ] && [[ "$out" == *"guard did not run"* ]]; then echo "PASS: missing command says the guard did not run"
else echo "FAIL: missing command — got $rc: $out"; fails=1; fi
# Padded and fed by here-string: see worker-send-alert.test.sh (#2507).
past_pipe_buf=200000
# The shim is what settings.json registers: with its script missing it says so
# and lets the call through (python3 on a missing path exits 2, which blocks).
cp "$here/block-footguns.sh" "$tmp/shim.sh"
event=$(jq -nc --argjson pad "$past_pipe_buf" '{tool_name:"Bash",tool_input:{command:"command rg foo"},pad:("x" * $pad)}')
out=$(bash "$tmp/shim.sh" 2>&1 <<<"$event"); rc=$?
if [ "$rc" = 0 ] && [[ "$out" == *"guard did not run"* ]]; then echo "PASS: shim without its script passes through, saying so"
else echo "FAIL: shim without script — got $rc: $out"; fails=1; fi
out=$(printf '%s' '{"tool_name":"Bash","tool_input":{"command":"command rg foo"}}' | bash "$here/block-footguns.sh" 2>&1); rc=$?
if [ "$rc" = 2 ] && [[ "$out" == *"Pass a path"* ]]; then echo "PASS: shim runs the guard"
else echo "FAIL: shim — got $rc: $out"; fails=1; fi
# Input that is not JSON is the harness's fault, not a command to judge.
out=$(printf 'not json' | python3 -I "$hook" 2>&1); rc=$?
if [ "$rc" = 0 ] && [[ "$out" == *"guard did not run"* ]]; then echo "PASS: unreadable input says the guard did not run"
else echo "FAIL: unreadable input — want exit 0 saying 'guard did not run', got $rc: $out"; fails=1; fi
# A non-Bash tool is not this guard's.
out=$(printf '%s' '{"tool_name":"Read","tool_input":{"file_path":"x"}}' | python3 -I "$hook" 2>&1); rc=$?
if [ "$rc" = 0 ] && [ -z "$out" ]; then echo "PASS: non-Bash tool ignored"
else echo "FAIL: non-Bash tool — got $rc: $out"; fails=1; fi

[ "$fails" = 0 ] && echo "ALL PASS" || { echo "FAILURES"; exit 1; }
