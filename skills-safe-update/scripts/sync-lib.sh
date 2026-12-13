#!/usr/bin/env bash
# The one-skill sync (synced.py's header), sourced by safe-update.sh, whose
# $SKILLS, $SCRIPT_DIR, protect_skills and commit_staged it uses.

# lock_path — the live lockfile. It sits beside the primary checkout, so a
# worktree of it resolves the same file.
lock_path(){
  local common
  if [ -n "${SKILL_LOCK:-}" ]; then echo "$SKILL_LOCK"; return; fi
  common=$(git -C "$SKILLS" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || common=
  case $common in */.git) echo "$(dirname "${common%/.git}")/.skill-lock.json" ;;
                       *) echo "$(dirname "$SKILLS")/.skill-lock.json" ;;
  esac
}

# on_default_branch — is $SKILLS on the branch a synced skill has to land on?
on_default_branch(){
  local cur default
  cur=$(git -C "$SKILLS" symbolic-ref -q --short HEAD) || return 1
  if default=$(git -C "$SKILLS" symbolic-ref -q --short refs/remotes/origin/HEAD); then
    [ "$cur" = "${default#origin/}" ]
  else
    [ "$cur" = main ] || [ "$cur" = master ]
  fi
}

# branch_ready — the checks sync and record share: a ticket branch of $SKILLS
# with nothing uncommitted.
branch_ready(){
  local dirty why=
  git -C "$SKILLS" symbolic-ref -q HEAD >/dev/null || why="has a detached HEAD"
  ! on_default_branch || why="is on the default branch"
  if [ -n "$why" ]; then
    echo "refused: $SKILLS $why; run this in a ticket branch's workspace (SKILLS_DIR=...)" >&2; return 1
  fi
  dirty=$(git -C "$SKILLS" status --porcelain) || return 1
  [ -z "$dirty" ] || { echo "refused: $SKILLS has uncommitted changes" >&2; return 1; }
}

# record_sync <skill> <tree-sha> — write the new hash into the branch.
record_sync(){
  python3 "$SCRIPT_DIR/synced.py" record "$1" "$2" --lock "$(lock_path)" \
    --extras "$SKILLS/.extra-skills.json" --synced "$SKILLS/.skill-sync.json"
}

# sync_skill <skill> — update one skill on this branch: commit upstream's
# current folder with the new hash recorded, then three-way merge your edits
# back over it (protect_skills). The live lock is not touched.
sync_skill(){
  local skill=$1 plan from to PRE POST one rc=0
  cd "$SKILLS" && branch_ready || return 1
  plan=$(python3 "$SCRIPT_DIR/synced.py" sync-plan "$skill" --lock "$(lock_path)" \
    --extras "$SKILLS/.extra-skills.json" --synced "$SKILLS/.skill-sync.json") || return 1
  IFS=$'\t' read -r from to <<<"$plan"
  [ -d "$skill" ] || { echo "refused: no $skill folder here" >&2; return 1; }
  PRE=$(git rev-parse HEAD) || return 1
  if [ "$from" != "$to" ]; then
    git rm -rqf -- "$skill" && git read-tree --prefix="$skill/" -u "$to" \
      && record_sync "$skill" "$to" \
      || { echo "sync of $skill failed part-way; undo: git -C $SKILLS reset --hard $PRE" >&2; return 1; }
  fi
  git add -A || return 1
  commit_staged "upstream: sync $skill" || rc=$?
  case $rc in
    0) ;;
    "$NOTHING_STAGED") echo "$skill: already at upstream $to"; return 0 ;;
    *) echo "upstream commit failed (exit $rc); undo: git -C $SKILLS reset --hard $PRE" >&2; return "$rc" ;;
  esac
  POST=$(git rev-parse HEAD) || return 1
  one=$(mktemp) || return 1
  printf '%s\t%s\n' "$skill" "$from" > "$one"
  protect_skills "$PRE" "$POST" "$one" || { rc=$?; rm -f "$one"; return "$rc"; }
  rm -f "$one"
  printf '%s' "$report"
  if [ ${#nobase[@]} -gt 0 ]; then echo "kept your version whole-file: ${nobase[*]}"; fi
  echo "DIGEST_PRE=$PRE"
  echo "DIGEST_POST=$POST"
  echo "DIGEST_CONFLICTED=${conflicted[*]:-}"
  [ ${#conflicted[@]} -eq 0 ] || { echo "resolve every marker, then: git -C $SKILLS add -A && git -C $SKILLS commit" >&2; return 1; }
}
