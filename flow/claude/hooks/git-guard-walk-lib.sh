# shellcheck shell=bash
# Sourced by block-dangerous-git.sh, never run; a check it wraps either returns
# or exits 2. `lead_dir` reads one literal leading `cd <absolute path> &&`. A
# command with more cds, or a `-C`/`--repo` word that is a variable, goes to
# git-guard-read.py's `walk`, and each push, removal and create it places is
# judged as its own command, `cd "<dir>" && <statement>`. Text the walk cannot
# place goes to the check unchanged, which refuses.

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

position_check() {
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
