# shellcheck shell=bash
# Sourced by block-dangerous-git.sh, never run: when a forced `git branch`
# delete loses nothing (C6, #3091). It reads the hook's COMMAND, SCAN, command
# views, cmd_substitutions, tokenizer_unsure, guard_read, lead_dir, LEAD and
# shell_expands; check_destroyers and check_git_flags call it before they block
# the delete.

# Does every forced `git branch` delete the command runs name only branches whose
# tip is reachable from a remote-tracking ref, so no commit is lost? 1 when any
# cannot be read or is not: text handed to a shell, a substitution naming
# `branch`, a name with an expansion, a branch that does not exist, a tip no
# remote-tracking ref holds, or a checkout that cannot be told.
branch_deletes_are_safe() {
  local out line dir tip n=0 dirs=() names=()
  command_views
  ! tokenizer_unsure "$COMMAND" || return 1
  ! grep -q branch <<<"$cmd_substitutions" || return 1
  lead_dir || return 1
  out=$(guard_read "$SCAN" branches) || return 1
  [[ "$out" == *$'\nOK' || "$out" == OK ]] || return 1
  while IFS= read -r line; do
    case "$line" in
      C*) dirs+=("${line#C}") ;;
      N*) names+=("${line#N}") ;;
      E) n=$((n + 1))
         dir=${LEAD:-$PWD}
         for tip in "${dirs[@]}"; do
           ! shell_expands "$tip" || return 1
           case "$tip" in /*) dir=$tip ;; *) dir=$dir/$tip ;; esac
         done
         [ "${#names[@]}" -gt 0 ] || return 1
         for tip in "${names[@]}"; do
           [[ "$tip" != -* ]] && ! shell_expands "$tip" || return 1
           tip=$(git -C "$dir" rev-parse --verify -q "refs/heads/$tip^{commit}" 2>/dev/null) || return 1
           [ -n "$(git -C "$dir" for-each-ref --contains "$tip" --count=1 --format=x refs/remotes 2>/dev/null)" ] || return 1
         done
         dirs=() names=() ;;
      *) return 1 ;;
    esac
  done < <(grep -v '^OK$' <<<"$out")
  [ "$n" -gt 0 ]
}
