# shellcheck shell=bash
# Sourced by block-dangerous-git.sh, never run: judging a push, a forced
# worktree removal and a `gh pr create` where each one runs (#3091). It reads
# the hook's COMMAND, SCAN, command views, hooks_dir, lead_dir, tokenizer_unsure
# and `cd_re`; a check it wraps either returns or exits 2.
#
# `lead_dir` reads one literal leading `cd <absolute path> &&`. A command with
# more cds, or a `-C`/`--repo` word that is a variable, goes to
# git-guard-read.py's `walk` (git_guard_walk.py): it places each push, removal
# and create in the directory current at its position, with a literal `NAME=...`
# resolved. Each is then judged as its own command, `cd "<dir>" && <statement>`,
# by the check as if that were all the command said. Text the walk cannot place
# goes to the check unchanged, which refuses as it always did.

WALK_STATE=   # owned here: "" not run, ok, or failed
WALK_DIRS=() WALK_SEGS=()
walk_read() {
  case "$WALK_STATE" in ok) return 0 ;; failed) return 1 ;; esac
  local field dir="" done_scan=0
  WALK_STATE=failed
  command_views
  ! tokenizer_unsure "$COMMAND" || return 1
  ! grep -qE 'GIT_(DIR|WORK_TREE|COMMON_DIR)=|--(git-dir|work-tree)' <<<"$SCAN" || return 1
  while IFS= read -r -d '' field; do
    case "$field" in
      D*) dir=${field#D} ;;
      S*) WALK_DIRS+=("$dir"); WALK_SEGS+=("${field#S}") ;;
      X*) return 1 ;;
      OK) done_scan=1 ;;
    esac
  done < <(printf '%s' "$SCAN" | python3 -I "$hooks_dir/git-guard-read.py" walk 2>/dev/null)
  [ "$done_scan" = 1 ] || return 1
  WALK_STATE=ok
}

# Run the check function $1, in each place the walk puts what it judges when
# the command is one `lead_dir` cannot read.
position_check() { # <check function>
  local plain walk=0 i
  plain=$(unquoted "$COMMAND")
  if grep -qE "$cd_re" <<<"$plain"; then lead_dir || walk=1; fi
  ! grep -qE '(^|[[:space:]])(-C|--repo|-R)(=|[[:space:]]+)\$' <<<"$plain" || walk=1
  if [ "$walk" = 0 ] || ! walk_read; then "$1"; return; fi
  for i in "${!WALK_SEGS[@]}"; do
    (
      COMMAND=${WALK_SEGS[i]}
      [ -z "${WALK_DIRS[i]}" ] || COMMAND="cd \"${WALK_DIRS[i]}\" && $COMMAND"
      SCAN=$COMMAND CMD_VIEWS_DONE=
      "$1"
    ) || exit 2
  done
}
