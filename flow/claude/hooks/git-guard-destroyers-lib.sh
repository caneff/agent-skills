# shellcheck shell=bash
# Sourced by block-dangerous-git.sh, never run: the tree and history discards,
# forced worktree removal, `git stash`, hook skipping, the gh default and the
# bare force-push. It reads the hook's COMMAND, SCAN, command views, split_segments, git_target,
# lead_dir, read_checkout and hooks_dir. Each check_* either returns or exits 2.

# --- Always-blocked: history/worktree destroyers. ---
DANGEROUS_PATTERNS=(
  "git ctm"
  "git-ctm"
  "git reset --hard"
  "reset --hard"
  "git clean -fd"
  "git clean -f"
  "git branch -D"
)
# `git checkout .` / `git restore .` throw away every uncommitted change in the
# tree. Match on the whole command, not on the two words being adjacent:
# `git restore --worktree .` and `git checkout -- .` are the same destruction
# with a flag in between, and an adjacency pattern misses both.
#
# The one safe form is `git restore --staged` without `--worktree`: that only
# unstages, and leaves the working tree alone.
# `has_dot_pathspec`, `restore_is_unstage_only` and `git_verb` read one command
# segment, so a chain is blocked when any one of its discards is. `git_verb`
# takes the verb first, then the segment.
# `.`, `./`, `./.`, `:/` and `:(top)` all name the whole tree or directory.
has_dot_pathspec() { echo "$1" | grep -qE '(^|[[:space:]])(\.(/\.?)*|:/\.?|:\(top\))([[:space:])]|$)'; }
restore_is_unstage_only() {
  echo "$1" | grep -q -- '--staged' && ! echo "$1" | grep -q -- '--worktree'
}
git_verb() {
  echo "$2" | grep -qE "(^|[[:space:](])git([[:space:]]+(-[Cc][[:space:]]+[^[:space:]]+|--[a-z-]+(=[^[:space:]]+)?))*[[:space:]]+$1([[:space:]]|\$)"
}

# A discard aimed at a linked worktree under `.scratch/` is the point of that
# worktree (#1387, widened from `mutation-*` by #1539): `.scratch/` is
# throwaway by convention, a disposable copy a reviewer or worker plants a
# mutation or a spike in, and a prefix list refuses the next new name. Its top
# level must itself sit under `.scratch/` and be a linked one: a plain
# directory under `.scratch/`, or one inside another worktree, is not one.
in_scratch() { # reads TARGET_TOP and TARGET_LINKED
  case "$TARGET_TOP" in */.scratch/*) ;; *) return 1 ;; esac
  [ "$TARGET_LINKED" = 1 ]
}
is_scratch_worktree() {
  git_target "$1" && in_scratch
}
discards_worktree() {
  has_dot_pathspec "$1" || return 1
  git_verb checkout "$1" || { git_verb restore "$1" && ! restore_is_unstage_only "$1"; } || return 1
  # `git commit -m "... git checkout -- . ..."` names a discard without
  # running one (#1539): the verb and the dot must both be words the shell
  # runs, unless a shell is handed the text. The unquoted words are only a
  # gate, so a quoted `-C` path cannot hide the target from the check above.
  command_views
  if [ "$cmd_handed" != 1 ]; then
    quote_views "$1"
    has_dot_pathspec "$BARE" && echo "$BARE" | grep -qwE 'checkout|restore' || return 1
  fi
  ! is_scratch_worktree "$1"
}

# The two segment loops fork several greps per segment, so each is fed only the
# segments that hold the verb it looks for: a long command of other words costs
# one grep, not a fork per line (#1423).

check_dot_discards() {
# A heredoc body fed to a shell runs, so it is read too (#2941).
read_text_for 'checkout|restore'
while IFS= read -r segment; do
  if discards_worktree "$segment"; then
    echo "BLOCKED: '$COMMAND' discards every uncommitted change under '.'. That part is the user's, not yours. HAND OFF: re-run the command without it, then give the user the exact line to run themselves. Do not attempt it yourself." >&2
    exit 2
  fi
done < <(split_segments "$COMMAND_TEXT" | grep -e checkout -e restore)
}

# A destroyer is matched in the command run, not in text an argument carries
# (#1539): `rg -n 'reset --hard' docs` and a commit message naming one are
# data. A pattern must be in the raw command (heredoc bodies included) before
# anything else is read, which keeps the lexer's views off the common path.
# It then blocks when it is a word the shell runs (CMD_BARE), when a shell is
# handed the text (`cmd_handed`, above: the raw text is read, heredoc body
# included), or when it sits inside a `$(...)` or backtick body, the only
# quoted text that still runs. A `$(...)` elsewhere in the command does not
# make the rest of it code.

destroyer_blocked() { # <pattern>
  local hint=""
  [ "$1" = "git branch -D" ] && hint=" FIRST try 'git branch -d' (lowercase), which is allowed: git itself refuses it on an unmerged branch, so it deletes the safe ones and needs no hand-off. 'git branch -D <name>' with each name literal is allowed too once its tip is on a remote-tracking ref (push it first). Hand off only what both refuse."
  echo "BLOCKED: '$COMMAND' matches protected pattern '$1'. That part is the user's, not yours.${hint} HAND OFF: re-run the command without it, then give the user the exact '! $1 ...' line to run themselves. Do not attempt it yourself." >&2
  exit 2
}

# `git clean -f --dry-run` holds the pattern and removes nothing (#2953): true
# when every `git clean -f` the shell runs is read as a dry run. Text handed to
# a shell, a substitution or `$'...'` is not read this way and stays refused.
only_dry_cleans() {
  local seen dry
  ! tokenizer_unsure "$COMMAND" || return 1
  ! printf '%s\n' "$cmd_substitutions" | grep -q 'git clean -f' || return 1
  seen=$(printf '%s\n' "$CMD_BARE" | grep -oE 'git clean -f' | wc -l)
  dry=$(guard_read "$SCAN" drycleans)
  [[ "$dry" =~ ^[0-9]+$ ]] && [ "$seen" -gt 0 ] && [ "$dry" -ge "$seen" ]
}

check_destroyers() {
for pattern in "${DANGEROUS_PATTERNS[@]}"; do
  printf '%s\n' "$COMMAND" | grep -qE "$pattern" || continue
  command_views
  if printf '%s\n' "$CMD_BARE" | grep -qE "$pattern" || [ "$cmd_handed" = 1 ] \
     || printf '%s\n' "$cmd_substitutions" | grep -qE "$pattern"; then
    [[ "$pattern" != "git clean"* ]] || ! only_dry_cleans || continue
    [ "$pattern" != "git branch -D" ] || ! branch_deletes_are_safe || continue
    destroyer_blocked "$pattern"
  fi
done
}

# --- Forced `git worktree remove` (#2491). ---
# It discards whatever the worktree holds, so it is allowed only when nothing
# is lost: a linked worktree under .scratch/, or one whose `git status` is
# empty. Anything this cannot resolve or read is refused: an unreadable tree is
# never a clean one. git-guard-worktree-remove.py reads the command's words, so
# quoted text is data; a removal handed to a shell is not read, only refused.
remove_unread() { # <why> [<absolute target>]
  local next="Give 'git -C <absolute path> worktree remove --force <absolute path>' as a plain command if its form is the cause, else hand the user the exact '! ' line."
  [ -z "${2:-}" ] || next="HAND OFF: give the user this line to run themselves: ! git worktree remove --force $(printf '%q' "$2")"
  echo "BLOCKED: '$COMMAND' forces a worktree removal, and this guard cannot tell that nothing would be lost ($1). $next" >&2
  exit 2
}
shell_expands() { # <word>
  case "$1" in *['$`*?[{']* | '~'*) return 0 ;; esac
  return 1
}
judge_removal() { # <why untold> <number of -C> <-C values...> <targets...>
  local why=$1 n=$2 dir target real status untracked changed
  shift 2
  [ -z "$why" ] || remove_unread "$why"
  lead_dir || remove_unread "$TARGET_WHY"
  dir=${LEAD:-$PWD}
  while [ "$n" -gt 0 ]; do
    ! shell_expands "$1" || remove_unread "a -C path the shell expands, '$1'"
    case "$1" in /*) dir=$1 ;; *) dir=$dir/$1 ;; esac
    shift; n=$((n - 1))
  done
  [ "$#" = 1 ] || remove_unread "$# targets named"
  target=$1
  ! shell_expands "$target" || remove_unread "a path the shell expands, '$target'"
  case "$target" in /*) ;; *) target=$dir/$target ;; esac
  real=$(realpath -e -- "$target" 2>/dev/null) || remove_unread "no such path, '$target'" "$target"
  # git takes a unique path suffix among its own worktrees before it reads the
  # word as a path, so the path must be one of them.
  git -C "$dir" worktree list --porcelain 2>/dev/null | grep -qxF -- "worktree $real" \
    && read_checkout "$real" && [ "$TARGET_LINKED" = 1 ] \
    || remove_unread "'$real' is not a linked worktree of the repository git runs in" "$real"
  in_scratch && return 0
  status=$(git -C "$real" status --porcelain --untracked-files=all --ignore-submodules=none 2>/dev/null) \
    || remove_unread "git status failed in '$real'" "$real"
  [ -n "$status" ] || return 0
  untracked=$(grep -c '^??' <<<"$status")
  changed=$(grep -vc '^??' <<<"$status")
  echo "BLOCKED: '$COMMAND' would lose $changed changed and $untracked untracked paths in $real. That part is the user's, not yours. HAND OFF: give the user this line to run themselves: ! git worktree remove --force $(printf '%q' "$real")" >&2
  exit 2
}
check_worktree_remove() {
  local plain field why="" done_scan=0 found=0 dirs=() targets=() finder rc
  local forced_re='worktree[[:space:]]+remove([[:space:]][^;&|]*)?[[:space:]](-[a-z]*f[a-z]*|--f[a-z]*)([[:space:])`]|$)'
  plain=$(printf '%s\n' "$COMMAND" | tr -d "'\"\\\\")
  [[ "$plain" == *worktree* && "$plain" == *remove* ]] || return 0
  command_views
  if grep -qE "$forced_re" <<<"$cmd_substitutions"; then
    remove_unread "it sits in a substitution"
  fi
  finder=$hooks_dir/git-guard-worktree-remove.py
  while IFS= read -r -d '' field; do
    case "$field" in
      C*) dirs+=("${field#C}") ;;
      T*) targets+=("${field#T}") ;;
      X*) why=${field#X} ;;
      E) found=$((found + 1))
         judge_removal "$why" "${#dirs[@]}" "${dirs[@]}" "${targets[@]}"
         why="" dirs=() targets=() ;;
      OK) done_scan=1 ;;
    esac
  done < <(printf '%s' "$COMMAND" | python3 "$finder" 2>/dev/null)
  # A shell handed text may hold a removal the finder, which reads words, did
  # not see (R4, #3091): one in a quoted body, piped in, or in a heredoc body
  # some shell may run. A removal on the command's own words, with a `python3
  # -c` in another pipeline, is not one.
  if [ "$done_scan" = 1 ] && [ "$cmd_handed" = 1 ]; then
    local in_words in_all
    in_words=$(grep -oE "$forced_re" <<<"$(unquoted "$SCAN")" | wc -l)
    in_all=$(grep -oE "$forced_re" <<<"$plain" | wc -l)
    if [ "$in_words" -gt "$found" ] || [ "$in_all" -gt "$in_words" ]; then
      remove_unread "it is handed to a shell"
    fi
  fi
  if [ "$done_scan" != 1 ]; then
    # Run again for what it says: its stderr must not mix into the fields above.
    why=$(printf '%s' "$COMMAND" | python3 "$finder" 2>&1 >/dev/null); rc=$?
    echo "BLOCKED: could not scan '$COMMAND' for a forced worktree removal (python3 $finder exited $rc): ${why##*$'\n'}" >&2
    exit 2
  fi
}

# --- Skipping the git hooks (#2421). ---
# The commit-identity guard is a git hook, so `--no-verify`, `commit -n` and a
# `core.hooksPath` override each turn it off. Read by words, quotes removed, by
# the tokenizer of block-footguns.py, since a quoted flag is still a flag and a
# message naming one is not. A scan that does not answer 0 or 3 blocks. The
# raw gate keeps python off the common path; it reads with quotes and
# backslashes dropped, so `--no-ver"ify"` still reaches the scan.

check_hook_bypass() {
if printf '%s\n' "$COMMAND" | tr -d "'\"\\\\" | grep -qiE 'no-veri|hookspath|alias\.|(^|[[:space:]])-[a-zA-Z]*n'; then
  scanner="$hooks_dir/block-footguns.py"
  found=$(printf '%s' "$COMMAND" | python3 "$scanner" --git-hook-bypass 2>&1); rc=$?
  if [ "$rc" = 3 ]; then
    local advice=""
    [[ "$found" != *"git merge"* ]] || advice=" To test a merge without making a commit, use 'git merge --no-commit'; to merge, plain 'git merge --no-edit', with the hooks on."
    echo "BLOCKED: '$COMMAND' skips the git hooks ($found), and the commit-identity guard is one. Run it without that; if a hook refuses, fix what it names.$advice A legitimate other identity: COMMIT_IDENTITY_OVERRIDE=\"<why>\". Anything else is the user's: hand them the exact '! ' line." >&2
    exit 2
  elif [ "$rc" != 0 ]; then
    echo "BLOCKED: could not scan '$COMMAND' for a git hook bypass (python3 $scanner exited $rc): $found" >&2
    exit 2
  fi
fi
}

# --- Setting the gh default (#1716). ---
# The gh default on origin is what makes a fork standalone (../WORKFLOW.md
# § Gate 1), so an agent setting it would loosen the merge check on its own
# say-so; gh's "run gh repo set-default" error invites exactly that. Judged per
# segment, so a read (`--view`, `git config --get`) exempts only itself. The
# key is read with quotes dropped, since `git config "remote.x.gh-resolved"`
# is the same key, while the verb must be a word the shell runs, so a commit
# message naming one is data. A shell handed the text, or a `$(...)` body, is
# read whole and blocks.

sets_gh_default='gh[[:space:]]+repo[[:space:]]+set-default|git[[:space:]]([^;&|]*[[:space:]])?config[[:space:]][^;&|]*gh-resolved'
reads_gh_default='set-default[[:space:]]+(-v|--view)([[:space:]]|$)|config[[:space:]]+(--get|--get-regexp)[[:space:]][^;&|]*gh-resolved'
gh_default_verb='(^|[[:space:](])(gh[[:space:]]+repo|git[[:space:]]([^;&|]*[[:space:]])?config)([[:space:]]|$)'
writes_gh_default() { # <segment>
  local plain
  plain=$(printf '%s' "$1" | tr -d "'\"")
  printf '%s\n' "$plain" | grep -qE "$sets_gh_default" || return 1
  printf '%s\n' "$plain" | grep -qE "$reads_gh_default" && return 1
  quote_views "$1"
  printf '%s\n' "$BARE" | grep -qE "$gh_default_verb"
}

check_gh_default() {
if printf '%s\n' "$COMMAND" | grep -qE "$sets_gh_default"; then
  command_views
  gh_default_set=0
  { [ "$cmd_handed" = 1 ] || printf '%s\n' "$cmd_substitutions" | grep -qE "$sets_gh_default"; } && gh_default_set=1
  while IFS= read -r segment; do
    writes_gh_default "$segment" && gh_default_set=1
  done < <(split_segments "$SCAN" | grep -e set-default -e gh-resolved)
  if [ "$gh_default_set" = 1 ]; then
    echo "BLOCKED: '$COMMAND' sets the gh default repo, which is what declares a fork standalone and loosens the merge check (WORKFLOW.md § Gate 1). That part is the user's, not yours. HAND OFF: re-run the command without it, then give the user the exact '! gh repo set-default <owner/name>' line to run themselves." >&2
    exit 2
  fi
fi
}

# --- `git stash` in a linked worktree (#1529). ---
# The stash stack lives in the common git dir: a push from a worker's worktree
# lands on the stack every worktree and session shares, and a pop takes
# whichever entry is on top, which may be another session's. Refused there:
# set work aside with a WIP commit. Allowed are the verbs that only read the
# stack or remove a named entry (`list`, `show`, `apply`, `drop`, `create`),
# so an entry found there can be read and removed; every other form is refused,
# bare `git stash` and one led by an option (an implicit push) included. The
# primary checkout keeps its stash. Each segment is read for its own target,
# with its quoted text dropped, so a verb inside quotes is data; a verb
# handed to a shell (`sh -c`) is not read, as this guard stops a drifting
# agent, not a determined one. A target that cannot be told is refused, since
# the guard cannot say the stack is safe.
stash_opt='(-[^[:space:]]+[[:space:]]+([^-[:space:]][^[:space:]]*[[:space:]]+)?)*'
stash_ok='(list|show|apply|drop|create)'
stash_mutates() { # <segment, quoted text dropped>
  echo "$1" | grep -qE "(^|[[:space:](])git[[:space:]]+${stash_opt}stash([[:space:]]|\$|\))" \
    && ! echo "$1" | grep -qE "(^|[[:space:](])git[[:space:]]+${stash_opt}stash[[:space:]]+${stash_ok}([[:space:]]|\$|\))"
}
stash_handoff() {
  echo "BLOCKED: '$COMMAND' $1. The stash stack is shared by every worktree and session, so a worker never changes it. Set the work aside with a WIP commit instead ('git add -A && git commit -m wip' takes untracked files too) and stack the fix commits on it. 'git stash list', 'show', 'apply' and 'drop' are allowed." >&2
  exit 2
}

check_stash() {
if printf '%s\n' "$COMMAND" | grep -q stash; then
  while IFS= read -r segment; do
    quote_views "$segment"
    stash_mutates "$BARE" || continue
    if ! git_target "$segment"; then
      stash_handoff "changes the stash stack, and this guard cannot tell which checkout git runs in (${TARGET_WHY}). Give 'git -C <absolute path> stash ...' with none of those"
    elif [ "$TARGET_LINKED" = 1 ]; then
      stash_handoff "changes the stash stack from a linked worktree"
    fi
  done < <(split_segments "$SCAN" | grep stash)
fi
}

# --- Bare force-push: blocked by `check_git_flags`, which reads git's flags per
# command (#637). `--force-with-lease` is fine and still goes through the
# ownership gate below like any other push. ---
force_push_blocked() {
  echo "BLOCKED: bare force-push in '$COMMAND' can destroy commits on origin. Use '--force-with-lease', or hand the user the exact '! git push --force ...' line." >&2
  exit 2
}

flags_blocked() { # <what the flags do>
  echo "BLOCKED: '$COMMAND' runs $1, read from git's flags. That part is the user's, not yours. HAND OFF: re-run the command without it, then give the user that git call, its own options and all, as a '! ' line to run themselves. Do not attempt it yourself." >&2
  exit 2
}

# --- The same destroyers and force-push, by git's flags (#2859). ---
# The checks above match adjacent text, so `clean -df`, `git -C <dir> branch -D`
# and `push -uf` pass them. git-guard-read.py reads each git call's verb and
# flags by words. A shell handed text gets the raw command, heredoc bodies
# included. A reader that does not answer blocks.
check_git_flags() {
  local plain text=$SCAN mode="" found
  plain=$(unquoted "$COMMAND")
  [[ "$plain" == *git* ]] && [[ "$plain" == *clean* || "$plain" == *branch* || "$plain" == *push* || "$plain" == *reset* ]] || return 0
  command_views
  [ "$cmd_handed" != 1 ] || { text=$COMMAND mode=--handed; }
  found=$(guard_read "$text" flags $mode)
  # A forced branch delete that loses nothing is read past, and the rest of the
  # command is read again for what else it does.
  if [ "$found" = branch ] && branch_deletes_are_safe; then
    found=$(guard_read "$text" flags $mode --no-branch)
  fi
  case "$found" in
    none) return 0 ;;
    clean) flags_blocked "a forced 'git clean'" ;;
    branch) flags_blocked "a forced 'git branch' delete" ;;
    reset) flags_blocked "a hard 'git reset'" ;;
    push) force_push_blocked ;;
    *) echo "BLOCKED: could not scan '$COMMAND' for a destructive git flag: ${found##*$'\n'}" >&2
       exit 2 ;;
  esac
}
