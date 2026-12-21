#!/usr/bin/env bash
# Check that the live ~/.claude matches this repo (#1224): settings.json is the
# link install.sh makes, every settings hook command is a repo path (#1942, not
# a ~/.claude/hooks link that waits on install.sh), every repo hook is
# registered in settings.json or named in hooks-manifest.sh as unregistered by
# design, both carriers of the interop repoint are in place, `claude` repoints
# at launch and every Windows MCP server starts through windows-session-exec
# (#1625). The repo copy of agy's settings.json is readable JSON (#2413:
# settings-lint.sh, whose autoMode checks find nothing to read in it); it is
# copy-only, so the live file is not compared. Prints one line per problem and
# exits 1 on any; exit 0 means all of it holds.
# --quiet prints nothing when all of it holds (for a SessionStart hook).
# A repo-local skill sharing a global skill's name, in the repo that holds the
# working directory (--cwd, default $PWD), is a problem line too (#2558).
# Usage: install-check.sh [--quiet] [--home <dir>] [--flow <dir>] [--cwd <dir>]
set -uo pipefail
flow="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
home="$HOME"
quiet=""
cwd="$PWD"
while [ $# -gt 0 ]; do
  case "$1" in
    --home) home="${2:?--home needs a dir}"; shift 2 ;;
    --flow) flow="${2:?--flow needs a dir}"; shift 2 ;;
    --cwd) cwd="${2:?--cwd needs a dir}"; shift 2 ;;
    --quiet) quiet=1; shift ;;
    *) echo "usage: install-check.sh [--quiet] [--home <dir>] [--flow <dir>] [--cwd <dir>]" >&2; exit 2 ;;
  esac
done
# shellcheck source=hooks-manifest.sh
. "$flow/hooks-manifest.sh" || { echo "cannot read $flow/hooks-manifest.sh" >&2; exit 2; }
settings="$flow/claude/settings.json"
problems=0
problem() { echo "PROBLEM: $*"; problems=$((problems + 1)); }

# A link counts only when it resolves to the repo file; a plain file is the
# #1412 drift, where repo edits stopped reaching live sessions.
linked_to() {
  [ -L "$1" ] && [ "$(readlink -f "$1")" = "$(readlink -f "$2")" ]
}

live_settings="$home/.claude/settings.json"
if [ -L "$live_settings" ]; then
  linked_to "$live_settings" "$settings" ||
    problem "$live_settings is a link to $(readlink -f "$live_settings"), not $settings"
elif [ -e "$live_settings" ]; then
  problem "$live_settings is a regular file, not a link to $settings: repo edits never reach live sessions and live edits never reach the repo. Merge its live-only entries into the repo copy, then re-run install.sh"
else
  problem "$live_settings is missing: run flow/install.sh"
fi

# The interop repoint's two carriers (its header says what each reaches). The
# settings path is checked against the primary checkout, which the live link
# reads from any worktree; bash says nothing when BASH_ENV names no file.
repoint="$flow/bin/wsl-interop-repoint.sh"
[ -e "$repoint" ] || problem "$repoint does not exist"
grep -qxF "$(repoint_bashrc_line "$repoint")" "$home/.bashrc" 2>/dev/null ||
  problem "wsl-interop-repoint.sh is not sourced from $home/.bashrc, so a new herdr pane shell can start on a dead WSL_INTEROP (run flow/install.sh)"
primary=$(git -C "$flow" worktree list --porcelain 2>/dev/null | sed -n '1s/^worktree //p')
want_bash_env="${primary:-${flow%/flow}}/flow/bin/wsl-interop-repoint.sh"
bash_env=$(jq -r '.env.BASH_ENV // empty' "$settings") ||
  { echo "cannot read env.BASH_ENV from $settings" >&2; exit 2; }
[ "$bash_env" = "$want_bash_env" ] ||
  problem "$settings has env.BASH_ENV [$bash_env], not $want_bash_env, so a Claude Code Bash call can start on a dead WSL_INTEROP"

# `claude` repoints at launch (wsl-interop-repoint.sh says why). It is checked
# where herdr starts it: an interactive shell reading ~/.bashrc, which an alias
# or a later definition can override. --rcfile reads that file alone, as a pane
# does after /etc/bash.bashrc, which defines no claude. No claude there is
# nothing to wrap; no answer at all is a problem, never a pass.
# setsid -w detaches from any controlling terminal so `timeout`'s background
# process group cannot stop `bash -i` with SIGTTIN/SIGTTOU under a PTY shell
# (#3010); -s KILL terminates interactive bash (which ignores SIGTERM) at the
# deadline so a stalled ~/.bashrc cannot resume and emit a partial answer.
claude_kind=$(HOME="$home" setsid -w timeout -s KILL 5 bash --rcfile "$home/.bashrc" -i -c \
  'printf "\n@kind=%s\n" "$(type -t claude)"; declare -f claude | grep -q __wsl_interop_repoint && echo "@repoints"' \
  </dev/null 2>/dev/null); probe_rc=$?
[ "$probe_rc" -lt 124 ] || claude_kind=""
kind=$(printf '%s\n' "$claude_kind" | sed -n 's/^@kind=//p')
if ! printf '%s\n' "$claude_kind" | grep -q '^@kind='; then
  problem "could not ask an interactive shell what claude is, so the launch repoint is unchecked"
elif [ "$kind" = function ]; then
  printf '%s\n' "$claude_kind" | grep -qx '@repoints' ||
    problem "claude in an interactive shell is a function that skips the interop repoint, so a claude started in an old herdr pane keeps a dead WSL_INTEROP (check $home/.bashrc after the repoint line)"
elif [ -n "$kind" ]; then
  problem "claude in an interactive shell resolves to [$kind], not the interop repoint's function, so a claude started in an old herdr pane keeps a dead WSL_INTEROP (check $home/.bashrc)"
fi

# A Windows MCP server starts through windows-session-exec (its header says
# why), user scope and project scope alike. A server is a Windows one when its
# command line names an .exe, or its command is a script that does without
# calling windows-session-exec itself; a script one of its args names is not
# read. ~/.claude.json is Claude Code's, not the repo's.
want_launcher="${primary:-${flow%/flow}}/flow/bin/windows-session-exec"
claude_json="$home/.claude.json"
if [ -e "$claude_json" ]; then
  servers=$(jq -r --arg wrap "$want_launcher" '
    [.mcpServers // {}, (.projects // {} | .[] | .mcpServers // {})] | .[] | to_entries[]
    | select(.value.command and .value.command != $wrap)
    | [.key, .value.command, (([.value.command] + (.value.args // [])) | join(" "))] | @tsv' "$claude_json") ||
    { echo "cannot read MCP servers from $claude_json" >&2; exit 2; }
  while IFS=$'\t' read -r name command line; do
    [ -n "$name" ] || continue
    if ! printf '%s\n' "$line" | grep -qiE '\.exe\b'; then
      file=$(type -P -- "$command") || continue
      grep -qiIE '\.exe\b' "$file" 2>/dev/null || continue
      grep -q windows-session-exec "$file" && continue
    fi
    problem "MCP server $name starts a Windows program outside $want_launcher, so it can land in session 0 with no desktop: make that its command, with the old command line as its args (computer-use/SKILL.md § Backends)"
  done <<< "$servers"
fi

# windows-mcp carries the OpenBLAS thread cap in its env, forwarded to Windows
# through WSLENV (#3129): without it the server commits about 0.9 GB there (its
# `dxcam` imports numpy). WSLENV is a colon list; a flagged entry does not count.
if [ -e "$claude_json" ]; then
  nocap=$(jq -r '
    [.mcpServers // {}, (.projects // {} | .[] | .mcpServers // {})] | .[] | to_entries[]
    | select(.key == "windows-mcp")
    | select((.value.env.OPENBLAS_NUM_THREADS // "") != "1"
        or (((.value.env.WSLENV // "") | split(":")) | index("OPENBLAS_NUM_THREADS")) == null)
    | .key' "$claude_json") ||
    { echo "cannot read MCP servers from $claude_json" >&2; exit 2; }
  while IFS= read -r name; do
    [ -n "$name" ] || continue
    problem "MCP server $name is registered without OPENBLAS_NUM_THREADS=1 in its env and OPENBLAS_NUM_THREADS in its WSLENV, so it commits about 0.9 GB of Windows memory (computer-use/SKILL.md § Backends)"
  done <<< "$nocap"
fi

# A hook the working settings.json lost since HEAD (#2004); see
# settings-hook-drops.sh for why this check carries the notice.
drops=$(bash "$(dirname "${BASH_SOURCE[0]}")/settings-hook-drops.sh" "$flow" 2>&1); rc=$?
if [ "$rc" != 0 ]; then
  hint=""; [ "$rc" = 1 ] && hint=" (restore it, or commit the change by hand)"
  while IFS= read -r line; do problem "$settings: $line$hint"; done <<< "$drops"
fi

# A misplaced autoMode block or a list missing "$defaults" is silent damage.
lint_out=$(bash "$(dirname "${BASH_SOURCE[0]}")/settings-lint.sh" "$settings" "$flow/agy/settings.json") || {
  while IFS= read -r line; do problem "${line#PROBLEM: }"; done <<< "$lint_out"
}

# A repo-local skill named like a global one, in this session's own repo.
# Which copy Claude Code runs is skills-sync/SKILL.md's to say.
sync="$flow/../skills-sync/skills-sync.sh"
if [ -f "$sync" ]; then
  shadow_out=$(AGENTS="${AGENTS:-$home/.agents/skills}" CLAUDE="${CLAUDE:-$home/.claude/skills}" \
    bash "$sync" --shadows-for "$cwd" 2>&1); rc=$?
  if [ "$rc" != 0 ]; then
    problem "skills-sync.sh --shadows-for $cwd exited $rc, so repo-local skills that shadow a global one are unchecked: $shadow_out"
  else
    while IFS= read -r line; do
      case "$line" in
        "SHADOWS_GLOBAL "*) rest=${line#SHADOWS_GLOBAL }
          problem "repo-local skill ${rest%% *} ${rest#* } has the name of a global skill; Claude Code runs the global one, so this repo's copy never loads" ;;
        "") ;;
        *) problem "$line" ;;
      esac
    done <<< "$shadow_out"
  fi
else
  problem "$sync does not exist, so repo-local skills that shadow a global one are unchecked"
fi

# Only the `hooks` block counts as registration: a path in `statusLine` or an
# `env` value is not a hook.
commands=$(jq -r '[.hooks | .. | objects | select(has("command")) | .command] | .[]' "$settings") ||
  { echo "cannot read hook commands from $settings" >&2; exit 2; }
in_array() { local x=$1; shift; for e in "$@"; do [ "$e" = "$x" ] && return 0; done; return 1; }
# A name in either list that no longer names a file is stale, so a rename
# cannot leave an exemption pointing at nothing.
for h in "${UNREGISTERED_BY_DESIGN[@]}" "${SOURCED_LIBS[@]}"; do
  [ -e "$flow/claude/hooks/$h" ] || problem "$h is named in hooks-manifest.sh but $flow/claude/hooks/$h does not exist"
done
for path in "$flow"/claude/hooks/*.sh; do
  h=$(basename "$path")
  case "$h" in *.test.sh) continue ;; esac
  in_array "$h" "${SOURCED_LIBS[@]}" && continue
  # The name ends the path component: `a.sh.disabled` and `xa.sh` are not `a.sh`.
  line=$(printf '%s\n' "$commands" | grep -E "/${h//./\\.}([[:space:]'\"]|\$)" | head -n1)
  if [ -z "$line" ]; then
    in_array "$h" "${UNREGISTERED_BY_DESIGN[@]}" ||
      problem "$h is not registered in $settings and is not listed in UNREGISTERED_BY_DESIGN"
  fi
done
# A hook is called by its repo path (#1942): a command naming a script under a
# `.claude/hooks/` directory is live only after a manual install.sh link, which
# is how #1907 broke every Stop. Only EXTERNAL_HOOKS may live there.
while IFS= read -r c; do
  [[ "$c" == *"/.claude/hooks/"* ]] || continue
  h=$(printf '%s' "$c" | grep -oE '/\.claude/hooks/[^[:space:]'"'"'"]+' | head -n1)
  h=${h##*/}
  in_array "$h" "${EXTERNAL_HOOKS[@]}" ||
    problem "$h is called through ~/.claude/hooks in $settings: call a repo hook as bash $flow/claude/hooks/$h so it is live exactly when its entry is; a script outside this repo goes in EXTERNAL_HOOKS (hooks-manifest.sh)"
done <<< "$commands"

if [ "$problems" = 0 ]; then
  [ -n "$quiet" ] || echo "install check: ok"
  exit 0
fi
exit 1
