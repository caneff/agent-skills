#!/usr/bin/env bash
# Contract test for install-check.sh: a fixture flow dir and a fixture
# HOME, one fault per case. The last case runs the check against this repo's
# own flow/ with a HOME linked the way install.sh links it, so a hook added
# here and never registered fails this suite, not a weekly digest.
# Run: bash flow/install-check.test.sh
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
check="$here/install-check.sh"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
fails=0

# The one definition of the ~/.bashrc line, also copied into each fixture's
# manifest below.
# shellcheck source=hooks-manifest.sh
. "$here/hooks-manifest.sh"
fixture() { # fixture <name> -> sets FLOW and HOME_DIR
  FLOW="$tmp/$1/flow"; HOME_DIR="$tmp/$1/home"
  mkdir -p "$FLOW/claude/hooks" "$HOME_DIR/.claude/hooks"
  printf 'EXTERNAL_HOOKS=(ext.sh)\nUNREGISTERED_BY_DESIGN=(quiet.sh)\nSOURCED_LIBS=(a-lib.sh)\n' > "$FLOW/hooks-manifest.sh"
  declare -f repoint_bashrc_line >> "$FLOW/hooks-manifest.sh"
  for h in a.sh a-lib.sh b.sh quiet.sh a.test.sh; do : > "$FLOW/claude/hooks/$h"; done
  mkdir -p "$FLOW/bin" "$FLOW/agy" "$tmp/$1/skills-sync" "$HOME_DIR/.agents/skills" "$tmp/$1/src"
  cp "$here/../skills-sync/skills-sync.sh" "$tmp/$1/skills-sync/skills-sync.sh"
  printf '{"permissions":{}}\n' > "$FLOW/agy/settings.json"
  # The live script, so its `claude` function is what the check reads; no socket
  # directory, so sourcing it starts no Windows process.
  printf 'WSL_INTEROP_SOCKET_DIR=%q\n. %q\n' "$tmp/no-sockets" "$here/bin/wsl-interop-repoint.sh" \
    > "$FLOW/bin/wsl-interop-repoint.sh"
  mkdir -p "$HOME_DIR/bin"; printf '#!/bin/sh\n' > "$HOME_DIR/bin/claude"; chmod +x "$HOME_DIR/bin/claude"
  printf '# theirs\n%s\n' "$(repoint_bashrc_line "$FLOW/bin/wsl-interop-repoint.sh")" > "$HOME_DIR/.bashrc"
  cat > "$FLOW/claude/settings.json" <<JSON
{"env":{"BASH_ENV":"$FLOW/bin/wsl-interop-repoint.sh"},"hooks":{"PreToolUse":[{"hooks":[
  {"type":"command","command":"bash /x/flow/claude/hooks/a.sh"},
  {"type":"command","command":"bash /x/flow/claude/hooks/b.sh","timeout":5}]}]}}
JSON
  ln -s "$FLOW/claude/settings.json" "$HOME_DIR/.claude/settings.json"
}
case_() {
  local name=$1 want=$2 needle=$3 out rc cmd
  cmd=(env -u BASH_ENV -u AGENTS -u CLAUDE "PATH=$HOME_DIR/bin:$PATH" "SRC_ROOT=$(dirname "$FLOW")/src"
    bash "$check" --home "$HOME_DIR" --flow "$FLOW" --cwd "${CWD_DIR:-$tmp}")
  if [ "${PTY:-0}" = 1 ]; then
    local pty_cmd
    pty_cmd=$(printf '%q ' "${cmd[@]}")
    out=$(env -u BASH_ENV SHELL=/bin/bash timeout -k 1 8 script -qec "$pty_cmd" /dev/null </dev/null 2>&1); rc=$?
  elif [ -n "${CASE_TIMEOUT:-}" ]; then
    out=$(timeout -k 1 "$CASE_TIMEOUT" "${cmd[@]}" 2>&1); rc=$?
  else
    out=$("${cmd[@]}" 2>&1); rc=$?
  fi
  if [ "$rc" != "$want" ]; then echo "FAIL: $name — want exit $want, got $rc"; echo "  out: $out"; fails=1; return; fi
  if [ -n "$needle" ] && [[ "$out" != *"$needle"* ]]; then echo "FAIL: $name — output missing '$needle'"; echo "  out: $out"; fails=1; return; fi
  echo "PASS: $name"
}

fixture ok;            case_ "healthy install passes" 0 ""
fixture shadow-here
sk="$HOME_DIR/.agents/skills/ok"; mkdir -p "$sk" "$tmp/shadow-here/src/repo-a/.claude/skills/ok" "$tmp/shadow-here/src/repo-a/sub" "$tmp/shadow-here/src/repo-b"
: > "$sk/SKILL.md"; : > "$tmp/shadow-here/src/repo-a/.claude/skills/ok/SKILL.md"
CWD_DIR="$tmp/shadow-here/src/repo-a/sub" case_ "a shadow in the session's repo is a PROBLEM line naming skill and dir" 1 "PROBLEM: repo-local skill ok ($tmp/shadow-here/src/repo-a/.claude/skills/ok)"
CWD_DIR="$tmp/shadow-here/src/repo-b" case_ "the same shadow from another repo prints nothing" 0 ""
fixture plain-settings
rm "$HOME_DIR/.claude/settings.json"; cp "$FLOW/claude/settings.json" "$HOME_DIR/.claude/settings.json"
case_ "settings.json as a plain file fails loudly" 1 "settings.json is a regular file"
fixture wrong-link
rm "$HOME_DIR/.claude/settings.json"; : > "$tmp/other.json"; ln -s "$tmp/other.json" "$HOME_DIR/.claude/settings.json"
case_ "settings.json linked elsewhere fails" 1 "settings.json"
fixture unregistered
: > "$FLOW/claude/hooks/c.sh"
case_ "a repo hook with no settings entry fails" 1 "c.sh is not registered"
fixture home-link-command
cat > "$FLOW/claude/settings.json" <<JSON
{"env":{"BASH_ENV":"$FLOW/bin/wsl-interop-repoint.sh"},"hooks":{"Stop":[{"hooks":[{"type":"command","command":"/x/.claude/hooks/b.sh"},{"type":"command","command":"bash /x/flow/claude/hooks/a.sh"}]}]}}
JSON
case_ "a hook called through ~/.claude/hooks, not a repo path, fails" 1 "b.sh is called through ~/.claude/hooks"
fixture home-link-quoted
jq '.hooks.PreToolUse[0].hooks += [{"type":"command","command":"bash \u0027/x/.claude/hooks/q.sh\u0027 session"}]' "$FLOW/claude/settings.json" > "$tmp/s.json"; cp "$tmp/s.json" "$FLOW/claude/settings.json"
case_ "a quoted ~/.claude/hooks path with arguments fails too" 1 "q.sh is called through ~/.claude/hooks"
fixture external-hook
jq '.hooks.PreToolUse[0].hooks += [{"type":"command","command":"bash \u0027/x/.claude/hooks/ext.sh\u0027 session"}]' "$FLOW/claude/settings.json" > "$tmp/s.json"; cp "$tmp/s.json" "$FLOW/claude/settings.json"
case_ "a hook named in EXTERNAL_HOOKS may live under ~/.claude/hooks" 0 ""

fixture stale-exemption
rm "$FLOW/claude/hooks/quiet.sh"
case_ "an UNREGISTERED_BY_DESIGN name with no file fails" 1 "quiet.sh is named in hooks-manifest.sh"
fixture libish-hook
: > "$FLOW/claude/hooks/new-lib.sh"
case_ "a library-named hook is not exempt by its name" 1 "new-lib.sh is not registered"
fixture disabled-suffix
cat > "$FLOW/claude/settings.json" <<'JSON'
{"statusLine":{"command":"bash /x/flow/claude/hooks/b.sh"},"hooks":{"Stop":[{"hooks":[{"type":"command","command":"bash /x/flow/claude/hooks/a.sh.disabled"}]}]}}
JSON
case_ "a path outside hooks, or a suffixed name, is not registration" 1 "a.sh is not registered"
fixture quiet-ok
out=$(bash "$check" --quiet --home "$HOME_DIR" --flow "$FLOW" 2>&1); rc=$?
if [ "$rc" = 0 ] && [ -z "$out" ]; then echo "PASS: --quiet prints nothing when healthy"
else echo "FAIL: --quiet healthy — rc=$rc out: $out"; fails=1; fi
out=$(bash "$check" --quiet --home "$tmp/nohome" --flow "$FLOW" 2>&1); rc=$?
if [ "$rc" = 1 ] && [[ "$out" == *PROBLEM* ]]; then echo "PASS: --quiet still prints a problem"
else echo "FAIL: --quiet unhealthy — rc=$rc out: $out"; fails=1; fi
fixture misplaced-automode
cat > "$FLOW/claude/settings.json" <<'JSON'
{"permissions":{"autoMode":{"allow":["$defaults"]}},"hooks":{"PreToolUse":[{"hooks":[
  {"type":"command","command":"bash /x/flow/claude/hooks/a.sh"},
  {"type":"command","command":"bash /x/flow/claude/hooks/b.sh"}]}]}}
JSON
case_ "a misplaced autoMode block fails the install check" 1 "permissions.autoMode"

fixture broken-agy
printf '{nope' > "$FLOW/agy/settings.json"
case_ "an agy settings.json that is not JSON fails the install check" 1 "agy/settings.json: not valid JSON"
fixture no-agy
rm "$FLOW/agy/settings.json"
case_ "a missing agy settings.json fails the install check" 1 "agy/settings.json: cannot read"

# The carriers of the interop repoint: with one missing a shell runs on
# a dead socket, and nothing else says so.
fixture no-bashrc
rm "$HOME_DIR/.bashrc"
case_ "a missing ~/.bashrc fails, naming the repoint" 1 "wsl-interop-repoint.sh is not sourced"
fixture bashrc-without-line
printf '# theirs\n' > "$HOME_DIR/.bashrc"
case_ "a ~/.bashrc without the repoint line fails" 1 "wsl-interop-repoint.sh is not sourced"
fixture bashrc-commented
printf '# %s\n' "$(repoint_bashrc_line "$FLOW/bin/wsl-interop-repoint.sh")" > "$HOME_DIR/.bashrc"
case_ "a commented-out repoint line fails" 1 "wsl-interop-repoint.sh is not sourced"
fixture no-bash-env
jq 'del(.env)' "$FLOW/claude/settings.json" > "$tmp/s.json"; cp "$tmp/s.json" "$FLOW/claude/settings.json"
case_ "settings.json with no BASH_ENV fails" 1 "env.BASH_ENV"
fixture wrong-bash-env
jq '.env.BASH_ENV="/x/other.sh"' "$FLOW/claude/settings.json" > "$tmp/s.json"; cp "$tmp/s.json" "$FLOW/claude/settings.json"
case_ "settings.json with some other BASH_ENV fails" 1 "env.BASH_ENV"
fixture no-script
rm "$FLOW/bin/wsl-interop-repoint.sh"
case_ "a repoint script gone from the repo fails" 1 "bin/wsl-interop-repoint.sh does not exist"
fixture bash-env-elsewhere
jq '.env.BASH_ENV="/nope/flow/bin/wsl-interop-repoint.sh"' "$FLOW/claude/settings.json" > "$tmp/s.json"; cp "$tmp/s.json" "$FLOW/claude/settings.json"
case_ "a BASH_ENV with the right name in the wrong checkout fails" 1 "env.BASH_ENV"
fixture bad-settings
printf '{nope' > "$FLOW/claude/settings.json"
case_ "settings.json jq cannot read is not reported as a missing key" 2 "cannot read env.BASH_ENV"

# A `claude` launched from a pane shell must repoint first (#1625): an alias,
# a later definition, or the plain binary bypasses it.
fixture claude-alias
printf 'alias claude="command claude"\n' >> "$HOME_DIR/.bashrc"
case_ "a claude alias in ~/.bashrc fails, naming the launch repoint" 1 "claude in an interactive shell resolves to [alias]"
fixture claude-redefined
printf 'claude() { command claude "$@"; }\n' >> "$HOME_DIR/.bashrc"
case_ "a later claude function that skips the repoint fails" 1 "claude in an interactive shell is a function that skips"
fixture claude-plain
printf '# theirs\n' > "$HOME_DIR/.bashrc"
case_ "with the repoint not sourced, claude is the plain binary and fails" 1 "claude in an interactive shell resolves to [file]"
fixture claude-unanswered
printf 'exit 3\n' > "$HOME_DIR/.bashrc"
case_ "an interactive shell that never answers fails, not reads as no claude" 1 "could not ask an interactive shell"
fixture claude-absent
printf 'PATH=/usr/bin:/bin\n%s\n' "$(repoint_bashrc_line "$FLOW/bin/wsl-interop-repoint.sh")" > "$HOME_DIR/.bashrc"
case_ "with no claude on an interactive PATH there is nothing to wrap" 0 ""

# Under a controlling terminal (agy's PTY, #3010), an interactive bash probe
# placed in its own process group by `timeout` stops on SIGTTIN/SIGTTOU and
# ignores SIGTERM, so `timeout` hangs until an outer deadline kills it.
fixture pty-ok
PTY=1 case_ "healthy install passes under a PTY" 0 "install check: ok"
fixture bashrc-hang-resume
printf 'sleep 7\nalias claude="command claude"\n' >> "$HOME_DIR/.bashrc"
CASE_TIMEOUT=8 case_ "a timed-out .bashrc does not resume and pass as healthy" 1 "could not ask an interactive shell"
fixture bashrc-term-ignore
printf 'while true; do sleep 1; done\n' >> "$HOME_DIR/.bashrc"
CASE_TIMEOUT=8 case_ "a looping .bashrc ignoring SIGTERM is still killed at the 5 s limit" 1 "could not ask an interactive shell"

# A Windows MCP server started outside windows-session-exec can land in
# session 0 (#2201): BASH_ENV never reaches an .exe, and a live boot socket does.
mcp() { # mcp <jq filter building .claude.json>
  jq -n --arg wrap "$FLOW/bin/windows-session-exec" "$1" > "$HOME_DIR/.claude.json"
}
fixture mcp-bare-exe
mcp '{mcpServers: {win: {command: "/mnt/c/x/win.exe", args: ["serve"]}}}'
case_ "an MCP server run as a bare .exe fails, naming it" 1 "MCP server win starts a Windows program"
fixture mcp-bash-exe
mcp '{mcpServers: {win: {command: "env", args: ["bash", "-c", "exec /mnt/c/x/Win.EXE serve"]}}}'
case_ "an .exe reached through a shell, outside the launcher, fails" 1 "MCP server win starts a Windows program"
fixture mcp-project-exe
mcp '{projects: {"/p": {mcpServers: {pw: {command: "powershell.exe", args: []}}}}}'
case_ "a project-scoped Windows MCP server fails too" 1 "MCP server pw starts a Windows program"
fixture mcp-script-exe
printf '#!/bin/sh\nexec "/mnt/c/x/Thing.exe" "$@"\n' > "$FLOW/bin/thing-wait"; chmod +x "$FLOW/bin/thing-wait"
mcp '{mcpServers: {thing: {command: "'"$FLOW/bin/thing-wait"'", args: []}}}'
case_ "a script command that execs an .exe itself fails" 1 "MCP server thing starts a Windows program"
fixture mcp-script-launched
printf '#!/bin/sh\nexec windows-session-exec "/mnt/c/x/Thing.exe" "$@"\n' > "$FLOW/bin/thing-wait"; chmod +x "$FLOW/bin/thing-wait"
mcp '{mcpServers: {thing: {command: "'"$FLOW/bin/thing-wait"'", args: []}}}'
case_ "a script command that starts its .exe through the launcher passes" 0 ""
fixture mcp-wrapped
mcp '{mcpServers: {"windows-mcp": {command: $wrap, args: ["/mnt/c/x/win.exe", "serve"], env: {OPENBLAS_NUM_THREADS: "1", WSLENV: "PATH/p:OPENBLAS_NUM_THREADS"}}, docs: {command: "uvx", args: ["docs-mcp"]}, web: {type: "http", url: "https://x"}}, projects: {"/p": {}}}'
case_ "a launched-through Windows server and non-Windows servers pass" 0 ""
fixture mcp-no-blas-cap
mcp '{mcpServers: {"windows-mcp": {command: $wrap, args: ["/mnt/c/x/win.exe", "serve"]}}}'
case_ "windows-mcp without the OpenBLAS cap fails, naming it" 1 "MCP server windows-mcp is registered without OPENBLAS_NUM_THREADS=1"
fixture mcp-blas-no-wslenv
mcp '{mcpServers: {"windows-mcp": {command: $wrap, args: ["x.exe"], env: {OPENBLAS_NUM_THREADS: "1", WSLENV: "PATH/p:OPENBLAS_NUM_THREADS/u"}}}}'
case_ "the cap with only a flagged WSLENV entry fails too" 1 "MCP server windows-mcp is registered without"
fixture mcp-wslenv-no-blas
mcp '{mcpServers: {"windows-mcp": {command: $wrap, args: ["x.exe"], env: {WSLENV: "OPENBLAS_NUM_THREADS"}}}}'
case_ "WSLENV forwarding without the cap value fails too" 1 "MCP server windows-mcp is registered without"
fixture mcp-unreadable
printf '{nope' > "$HOME_DIR/.claude.json"
case_ "a ~/.claude.json jq cannot read is not read as no servers" 2 "cannot read MCP servers"

fixture dropped-hook
# The repo root is the fixture's parent, as in the real tree: the BASH_ENV check
# derives the primary checkout from `git worktree list`.
git -C "$FLOW/.." init -q; . "$here/../tests/fixture-identity.sh"; fixture_identity "$FLOW/.." "$tmp" || exit 2
git -C "$FLOW/.." add -A; git -C "$FLOW/.." commit -q -m base
jq 'del(.hooks.PreToolUse[0].hooks[1])' "$FLOW/claude/settings.json" > "$tmp/s.json"; cp "$tmp/s.json" "$FLOW/claude/settings.json"
case_ "a hook command dropped since HEAD fails, naming it (#2004)" 1 "dropped hook: bash /x/flow/claude/hooks/b.sh"
git -C "$FLOW" checkout -q -- claude/settings.json
case_ "the same install passes once the drop is restored" 0 ""
printf '{nope' > "$FLOW/claude/settings.json"; git -C "$FLOW/.." commit -q -am broken
git -C "$FLOW/.." show HEAD~1:flow/claude/settings.json > "$FLOW/claude/settings.json"
case_ "a HEAD settings.json that is not JSON is reported, not read as no drop" 1 "unreadable: HEAD"

real_home="$tmp/real-home"; mkdir -p "$real_home/.claude/hooks"
repoint_bashrc_line "$here/bin/wsl-interop-repoint.sh" > "$real_home/.bashrc"
# shellcheck source=hooks-manifest.sh
. "$here/hooks-manifest.sh"
ln -s "$here/claude/settings.json" "$real_home/.claude/settings.json"
out=$(bash "$check" --home "$real_home" --flow "$here" 2>&1); rc=$?
if [ "$rc" = 0 ]; then echo "PASS: this repo's hooks are all registered by repo path or unregistered by design"
else echo "FAIL: this repo's flow/ — $out"; fails=1; fi

[ "$fails" = 0 ] && echo "ALL PASS" || { echo "FAILURES"; exit 1; }
