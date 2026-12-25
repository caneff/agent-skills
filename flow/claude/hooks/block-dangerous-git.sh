#!/bin/bash
# Git guardrails (PreToolUse, Bash). Narrow guards; everything else is the agent's business.
#   - PUSH is gated on OWNERSHIP of the repo it is sent to (`push_target` resolves the
#     remote in git's own order), not on branch or file type. An
#     owner that is the user's (the `gh` login, or one on common/owned-owners.txt) may be
#     pushed to, default branch included, and a fork counts as itself, never as its parent
#     (Chris, 2026-11-09: a fork he publishes from is his). Anyone else's repo is blocked,
#     and the agent hands the user the push and PR lines: the outward-facing step is the
#     user's. A push whose target cannot be told (a `cd` that is not one literal leading
#     `cd <absolute path>`, a comment, a word that is no remote) is refused, and the
#     ownership lookup FAILS CLOSED: gh erroring, no network or an unreadable owned-owners
#     list means blocked.
#   - `gh pr create` is gated on the PR's base repo: every repo the command names, and every
#     repo gh could default to when it names none. That keeps an agent from opening a PR
#     upstream from an owned fork. The default is read from the session's checkout or one
#     literal leading `cd <absolute path> &&`; any other cd, or an expansion in the repo
#     named, is refused. A create from a worker workspace (a `.claude/worktrees/`
#     or agy worktree, or an `implement-<n>` branch) is refused whatever its base:
#     `implement/pr_tail.py` opens that one, after its `Door:` check.
#   - `gh pr merge` (and `implement/pr_settle.py ... --merge`, which runs one) is gated on
#     the same OWNERSHIP: this checkout's base (a fork's parent, except a standalone fork,
#     per flow/claude/WORKFLOW.md § Gate 1) and every repo the line names must be the
#     user's. A merge naming no repo is judged in the checkout gh runs in, and refused
#     when that cannot be told or it has neither an origin nor a resolved gh default.
#     Only the command is matched: quoted text (a grep pattern, a commit message)
#     is data unless a shell runs it. The `ready-for-human` exception (the user merges that
#     ticket's PR) is enforced by `/implement`'s prose, not here: a squash merge on the
#     user's own repo is undone with a revert.
#   - Setting the gh default (`gh repo set-default`, or a `git config` write of
#     `gh-resolved`) is refused: it declares a fork standalone and loosens the merge check,
#     so it is the user's call.
#   - `git stash` that adds or takes an entry is refused in a linked worktree: the stack is
#     shared by every worktree and session.
#   - Skipping the git hooks is refused.
#   - A forced `git worktree remove` is refused unless nothing is lost: a linked worktree
#     under `.scratch/`, or a tree with no uncommitted and no untracked changes. A target that
#     cannot be read is refused.
#   - History/worktree destroyers and bare force-pushes stay blocked; those guard against
#     losing work, not against skipping a review lane.
# The user lands anything via the `!` prefix, which never passes through this hook.
#
# The checks are sourced siblings, run in order: git-guard-destroyers-lib.sh (tree and
# history discards, forced worktree removal, stash, hook skipping, gh default, force-push),
# git-guard-ownership-lib.sh (owner lookup and cache, merge, PR create),
# git-guard-worker-lib.sh (a worker's PR route), git-guard-push-lib.sh (push target and
# policy), git-guard-walk-lib.sh (several cds judged by position) and
# git-guard-branch-lib.sh (a forced branch delete that loses nothing).

# Input that cannot be read is refused, never read as an empty command.
# `jq -e` fails on empty input too.
refuse_unread() {
  echo "BLOCKED: $1, so this guard cannot scan the command." >&2
  exit 2
}
INPUT=$(cat)
command -v jq >/dev/null 2>&1 || refuse_unread "jq is not on PATH"
COMMAND=$(printf '%s' "$INPUT" | jq -er '.tool_input.command | strings' 2>/dev/null) \
  || refuse_unread "jq could not read a .tool_input.command string from the hook input"

# The libs resolve beside this file's real location: a hook run through a link finds
# nothing beside the link. A missing lib blocks: without it a check is gone or no pattern
# can match.
hooks_dir="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
for lib in command-scan-lib.sh git-guard-destroyers-lib.sh \
    git-guard-ownership-lib.sh git-guard-worker-lib.sh git-guard-push-lib.sh \
    git-guard-walk-lib.sh git-guard-branch-lib.sh; do
  # shellcheck source=/dev/null
  . "$hooks_dir/$lib" 2>/dev/null || { echo "BLOCKED: $hooks_dir/$lib is missing, so this guard cannot scan the command." >&2; exit 2; }
done

# Detection uses $SCAN (heredoc bodies stripped, see the lib); error messages
# still quote the original $COMMAND.
SCAN=$(printf '%s\n' "$COMMAND" | strip_heredocs)

# What counts as text handed to a shell, defined once for every guard below: a shell with
# `-c`, `eval`, a pipe or heredoc into a shell, the commands that hand their argument to
# one (`xargs`, `watch`, `parallel`, `ssh`, `tmux send-keys`, `python -c`) and git's own
# runners (`submodule foreach`, `rebase -x`, a `-c alias.<n>=!...`). Matched in the
# quote-dropped view, so the word `sh` inside a string is not one. A hit makes the guard
# read the raw text, which over-blocks and never lets one through; a program that runs its
# argument under another name is not read: this guard stops a drifting agent, not a
# determined one.
cmd_start='(^|[;&|(`[:space:]])'
shell_word='([^[:space:];&|(]*/)?(bash|sh|zsh|dash|ksh)'
shell_runners='eval|xargs|watch|parallel|ssh|tmux[[:space:]]+send-keys|python3?[[:space:]]+-c|git[[:space:]]+submodule[[:space:]]+foreach|git[[:space:]]+([^;&|]*[[:space:]])?rebase[[:space:]]([^;&|]*[[:space:]])?(-x|--exec)'
# What may stand between a shell and the heredoc that is its script: options,
# `/dev/stdin` and redirections.
stdin_opts='([[:space:]]+(-[a-zA-Z]*[oO][[:space:]]+[a-z]+|-[^[:space:];&|<]*|/dev/(stdin|fd/0)|[0-9]*>+&?[^[:space:];&|<]*))*'
shell_handed="$cmd_start(${shell_word}[[:space:]]+(-[^[:space:]]+[[:space:]]+)*-[a-z]*c|${shell_runners})([[:space:]]|\$)|\|[[:space:]]*${shell_word}([[:space:]]|\$)|${cmd_start}${shell_word}${stdin_opts}[[:space:]]*<<|alias\.[^[:space:]=]+="
# The words a shell runs, from one lexer pass over the whole command: CMD_BARE
# drops quoted text, CMD_EXPANDS keeps what `$(...)` and backticks still run.
# The pass costs two awk forks, so it runs on first need: a command
# that no raw gate below matches never pays for it.
CMD_VIEWS_DONE=   # owned here: an inherited value would skip the lexer
command_views() {
  [ -n "$CMD_VIEWS_DONE" ] && return 0
  CMD_VIEWS_DONE=1
  quote_views "$SCAN"
  CMD_BARE=$BARE
  CMD_EXPANDS=$EXPANDS
  cmd_handed=0
  printf '%s\n' "$CMD_BARE" | grep -qE "$shell_handed" && cmd_handed=1
  cmd_substitutions=$(printf '%s' "$CMD_EXPANDS" | tr '\n' ' ' | grep -oE '\$\(.*\)|`[^`]*`')
  return 0
}
# The text $1 as command segments, one per line. The cut ignores quotes, so a quoted `;`
# splits too; a reader that needs quotes respected cuts a quote-dropped view instead.
split_segments() {
  printf '%s\n' "$1" | sed -e ':a' -e '/\\$/{N;s/\\\n/ /;ba' -e '}' | sed -E 's/(&&|\|\||;|\|)/\n/g'
}
# A `cd` or `pushd` anywhere in the command: git, and gh, then run somewhere
# this hook cannot read. `git_target` accepts one literal leading
# `cd <absolute path> &&` (`lead_cd_re`), for a push and for `gh pr create`.
cd_re='(^|[;&|(`[:space:]])(cd|pushd)([[:space:]]|$)'
unquoted() { printf '%s' "$1" | tr -d "'\"\\\\"; }
# git-guard-read.py's answer on the text $1, its errors included: a caller
# takes anything but the answer it knows as a hit.
guard_read() {
  printf '%s' "$1" | python3 -I "$hooks_dir/git-guard-read.py" "${@:2}" 2>&1
}
# May the tokenizer misread what the text $1 runs: it is handed to a shell, or
# holds `$'...'`, whose escapes it reads only in part (`\c`, locale forms).
# After `command_views`.
tokenizer_unsure() { [ "$cmd_handed" = 1 ] || [[ "$1" == *"\$'"* ]]; }
# Does the text $1 run a cd or pushd? `cd_re` is the cheap gate; the words then decide, so
# one inside quotes or a comment is data. Where the tokenizer is unsure, any match of the
# gate counts, and a reader that does not answer `none` counts as a cd.
runs_cd() {
  local plain
  plain=$(unquoted "$1")
  printf '%s\n' "$plain" | grep -qE "$cd_re" || return 1
  command_views
  ! tokenizer_unsure "$1" || return 0
  [ "$(guard_read "$1" cd)" != none ]
}
# A literal leading `cd <absolute path> &&`: the path bare, or in one
# pair of quotes, with no expansion in it. Groups 2-4 are the path, 5 the rest.
# An unquoted path may start `~/` (or be `~`), which `git_target` expands to
# $HOME as bash does; a quoted `~` is text to bash, so it stays refused.
lead_cd_re='^[[:space:]]*cd[[:space:]]+("(/[^"$`\\]*)"|'"'"'(/[^'"'"'$`\\]*)'"'"'|(~?/[^[:space:]"'"'"'$`\\;&|()]*|~))[[:space:]]*&&(.*)$'

# `push_re` for text handed to a shell, read with its quotes dropped, where a
# separator can sit against `push`.
handed_push_re=${push_re%'([[:space:]]|$)'}'([[:space:]`;&|)]|$)'

# Where a command's git runs before any `-C`: sets LEAD to the path of one literal leading
# `cd <absolute path> &&`, empty without one. Returns 1, TARGET_WHY saying why, when
# anything else can move git off that directory: another `cd`, a `GIT_DIR`-style variable
# or flag.
lead_dir() {
  local rest what
  TARGET_WHY="a cd or pushd in the command"
  # A literal leading `cd <absolute path> &&` sets the directory every later segment runs in.
  # Any other cd, a path with an expansion in it (bar a leading `~`) or with a `..` stays
  # refused: realpath resolves `link/..` through the link and bash's cd drops it as text,
  # so the two would name different checkouts.
  # A heredoc body fed to a shell runs too, so it is read with the rest.
  local text=$SCAN
  if [[ "$COMMAND" == *'<<'* ]]; then
    read_command_text
    text=$COMMAND_TEXT
  fi
  LEAD="" rest=$text
  if [[ "$text" =~ $lead_cd_re ]]; then
    LEAD=${BASH_REMATCH[2]}${BASH_REMATCH[3]}${BASH_REMATCH[4]}
    rest=${BASH_REMATCH[5]}
    case "$LEAD" in
      '~' | '~/'*)
        TARGET_WHY="a leading cd ~ with no absolute \$HOME"
        case "$HOME" in /*) ;; *) return 1 ;; esac
        LEAD=${HOME%/}${LEAD#\~}; LEAD=${LEAD:-/} ;;
    esac
    TARGET_WHY="a '..' in the leading cd path"
    case "/$LEAD/" in */../*) return 1 ;; esac
    TARGET_WHY="a cd or pushd in the command"
  fi
  runs_cd "$rest" && return 1
  TARGET_WHY="a GIT_DIR-style variable or flag"
  echo "$SCAN" | grep -qE 'GIT_(DIR|WORK_TREE|COMMON_DIR)=|--(git-dir|work-tree)' && return 1
  return 0
}
# The checkout holding directory $1: sets TARGET_TOP, its top level, and TARGET_LINKED, 1
# for a linked worktree. Returns 1 when $1 is in no checkout.
read_checkout() {
  local gitdir common
  TARGET_TOP="" TARGET_LINKED=0
  TARGET_TOP=$(git -C "$1" rev-parse --show-toplevel 2>/dev/null) || return 1
  gitdir=$(git -C "$1" rev-parse --absolute-git-dir 2>/dev/null) || return 1
  common=$(git -C "$1" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || return 1
  [ "$gitdir" != "$common" ] && TARGET_LINKED=1
  return 0
}
# The checkout a command segment ($1) runs git in: `git -C <path>` or the directory
# `lead_dir` gives, resolved with realpath so a `..` or a symlink cannot name another
# checkout. A second `-C`, a comment or a path that does not resolve is refused, not parsed.
# Returns 1, TARGET_WHY saying why, when the directory cannot be told; else 0 with
# `read_checkout`'s TARGET_TOP and TARGET_LINKED.
git_target() {
  local dir real what
  TARGET_TOP="" TARGET_LINKED=0
  lead_dir || return 1
  TARGET_WHY="a '#' in the command"
  case "$1" in *'#'*) return 1 ;; esac
  TARGET_WHY="more than one -C"
  [ "$(echo "$1" | grep -oE '(^|[[:space:]])-C[[:space:]]' | wc -l)" -le 1 ] || return 1
  dir=$(echo "$1" | grep -oE '(^|[[:space:]])-C[[:space:]]+[^[:space:]]+' | sed -E 's/^[[:space:]]*-C[[:space:]]+//')
  what="a -C path"
  [ -n "$dir" ] || { dir=.; [ -z "$LEAD" ] || what="the leading cd path"; }
  dir=$(printf '%s' "$dir" | tr -d "'\"")
  [ -z "$LEAD" ] || case "$dir" in /*) ;; *) dir=$LEAD/$dir ;; esac
  TARGET_WHY="$what that does not resolve to a checkout ('$dir')"
  real=$(realpath -- "$dir" 2>/dev/null) || return 1
  read_checkout "$real"
}

check_dot_discards
check_destroyers
position_check check_worktree_remove
check_hook_bypass
check_gh_default
check_stash
check_git_flags
check_merge
position_check check_pr_create
position_check check_worker_pr
position_check check_push

exit 0
