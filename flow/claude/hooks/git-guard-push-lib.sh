# shellcheck shell=bash
# Sourced by block-dangerous-git.sh, never run: push-target resolution and the
# push policy. It reads the hook's COMMAND, SCAN, push_re, split_segments,
# git_target and the ownership lib's lookups. check_push either returns or
# exits 2.

# --- Push policy: judged by the repo each push is sent to. ---
# The repository a push segment $1 names, into PUSH_WORD (empty when none):
# the first word after `push` that is not an option, an option's value or a
# redirection, or the value of `--repo`. Quotes and parentheses are dropped,
# so a quoted remote name counts; an `&` ends the command.
push_named_remote() {
  local w words after=0 skip=0 repo_next=0 stop
  PUSH_WORD=""
  set -f
  read -r -a words <<< "$(printf '%s' "$1" | tr -d "'\"()")"
  set +f
  for w in "${words[@]}"; do
    if [ "$after" = 0 ]; then [ "$w" = push ] && after=1; continue; fi
    [ "$skip" = 1 ] && { skip=0; continue; }
    case "$w" in
      *'<' | *'>') skip=1; continue ;;
      *'<'* | *'>'*) continue ;;
    esac
    stop=0
    case "$w" in *'&'*) w=${w%%&*}; stop=1 ;; esac
    if [ -n "$w" ]; then
      [ "$repo_next" = 1 ] && { PUSH_WORD=$w; return; }
      case "$w" in
        --repo=*) PUSH_WORD=${w#--repo=}; return ;;
        --repo) repo_next=1 ;;
        -o | --push-option | --receive-pack | --exec) skip=1 ;;
        -*) ;;
        *) PUSH_WORD=$w; return ;;
      esac
    fi
    [ "$stop" = 1 ] && return
  done
}
# The URLs a push segment $1 sends to, one per line, into PUSH_URLS. The
# remote is the one the command names, else the branch's pushRemote,
# remote.pushDefault, the branch's remote, then origin: git's own order. It is
# read in the checkout `git_target` resolves, so a `cd` other than a leading `cd <absolute path> &&`, a comment or a
# GIT_DIR is refused, not guessed at. PUSH_REMOTE is the remote's name when it
# is a configured one, for the block text; a URL the command spells out is
# never printed, as it can carry a token. 3, PUSH_WHY saying why, when the
# target cannot be told.
push_target() {
  local dir branch
  OWNERSHIP_ERR="" OWNERSHIP_REPO="" PUSH_REMOTE=""
  git_target "$1" || { PUSH_WHY=$TARGET_WHY; return 3; }
  dir=$TARGET_TOP
  push_named_remote "$1"
  case "$PUSH_WORD" in *'$'* | *'`'*) PUSH_WHY="the remote is a shell expansion, '$PUSH_WORD'"; return 3 ;; esac
  if [ -z "$PUSH_WORD" ]; then
    branch=$(git -C "$dir" symbolic-ref -q --short HEAD)
    [ -n "$branch" ] && PUSH_WORD=$(git -C "$dir" config "branch.$branch.pushRemote")
    [ -n "$PUSH_WORD" ] || PUSH_WORD=$(git -C "$dir" config remote.pushDefault)
    [ -n "$PUSH_WORD" ] || [ -z "$branch" ] || PUSH_WORD=$(git -C "$dir" config "branch.$branch.remote")
    PUSH_WORD=${PUSH_WORD:-origin}
  fi
  if PUSH_URLS=$(git -C "$dir" remote get-url --push --all "$PUSH_WORD" 2>/dev/null); then
    PUSH_REMOTE=$PUSH_WORD
    return 0
  fi
  # Not a configured remote: a URL or a path, with `insteadOf` applied the
  # way git applies it. A bare word that is neither is refused.
  case "$PUSH_WORD" in
    . | */* | *:*)
      PUSH_URLS=$(git -C "$dir" ls-remote --get-url "$PUSH_WORD" 2>/dev/null) || PUSH_URLS=$PUSH_WORD ;;
    *) PUSH_WHY="'$PUSH_WORD' is no remote configured in $dir, nor a URL or a path"; return 3 ;;
  esac
}
push_is_owned() { # <segment>
  local url
  push_target "$1" || return
  while IFS= read -r url; do
    url_is_owned "$url" || return
  done <<< "$PUSH_URLS"
}

check_push() {
local text re=$push_re
# Text handed to a shell is read whole, heredoc bodies included, and with its
# quotes dropped, since one can sit against `git` or `push` (#2939).
read_text_for push
text=$COMMAND_TEXT
if [ "$cmd_handed" = 1 ]; then
  text=$(unquoted "${text//\\$'\n'/ }") re=$handed_push_re
fi
if echo "$text" | grep -qE "$re"; then
  while IFS= read -r segment; do
    push_is_owned "$segment"; rc=$?
    case "$rc" in
      0) continue ;;
      2) lookup_blocked "" ;;
      3) echo "BLOCKED: '$COMMAND' pushes, and this guard cannot tell where to ($PUSH_WHY). Give the push as 'git -C <absolute path> push <remote> <branch>' with a configured remote, and no comment or shell expansion, and no cd but a leading 'cd <absolute path> &&' (or 'cd ~/<path> &&')." >&2 ;;
      *) echo "BLOCKED: pushing to a repo you don't own.$(unseen_note) This push goes to $OWNERSHIP_REPO${PUSH_REMOTE:+, through remote '$PUSH_REMOTE'}. Hand the user the exact '! git push -u <remote> <branch>' line and a drafted '! gh pr create ...' line to run in their own shell — the outward-facing step is theirs, not yours." >&2 ;;
    esac
    exit 2
  done < <(split_segments "$text" | grep -E "$re")
fi
}
