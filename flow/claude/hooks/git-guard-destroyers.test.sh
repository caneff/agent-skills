#!/usr/bin/env bash
# Tree and history discards, gh default and force-push
# (git-guard-destroyers-lib.sh).
# Run: bash flow/claude/hooks/git-guard-destroyers.test.sh
set -uo pipefail
# shellcheck source=git-guard-testlib.sh
. "$(dirname "${BASH_SOURCE[0]}")/git-guard-testlib.sh" || exit 1
export STUB_LOGIN=caneff STUB_OWNER=caneff
git -C "$repo" commit -q --allow-empty -m init

# Unrelated destructive guards survive the rework.
run "history destroyer still blocked" 2 "git reset --hard HEAD~3" "BLOCKED"
run "bare force-push still blocked" 2 "git push --force origin main" "BLOCKED"

# The rejection message must name the matched pattern generically — not lean
# on gh-pr-merge-specific wording for a different pattern. The rest of the
# message is prose, which this suite does not pin.
run "history destroyer message names its own pattern, not gh pr merge" 2 \
  "git reset --hard HEAD~3" "protected pattern 'git reset --hard'"

# A protected pattern anywhere in a compound chain still blocks the whole
# chain (whole-command matching, unchanged), and the message names the
# specific segment that tripped it.
run "chain blocked names the tripping segment's pattern" 2 \
  "ls -la && git branch -D foo" "protected pattern 'git branch -D'"

git -C "$repo" worktree add -q --detach "$tmp/clean-wt"  # a removal #2491 allows
# The force-push guard is per segment: a `--force` that belongs to some other
# command in the chain, or a `push` that is only a word in a path, is not a
# force-push (#637 — three false blocks in one burn).
run "force on a non-push segment after a push allowed" 0 \
  "git push -q origin b; git worktree remove --force $tmp/clean-wt"
run "pre-push path plus worktree remove --force allowed" 0 \
  "ls .git/hooks/pre-push && git worktree remove --force $tmp/clean-wt"
run "git -C push -f still blocked" 2 "git -C /r push -f origin main" "force-push"
run "force-push in a later segment still blocked" 2 \
  "git fetch && git push --force origin main" "force-push"

# An escaped quote in $'...' must not hide a destroyer after it (#3094).
run "reset --hard after an ANSI-C quoted word blocked" 2 \
  "echo \$'it\\'s' && git reset --hard HEAD~1" "BLOCKED"
run "clean -fd after an ANSI-C quoted word blocked" 2 \
  "echo \$'it\\'s' && git clean -fd" "BLOCKED"
run "force-push after an ANSI-C quoted word blocked" 2 \
  "echo \$'it\\'s' && git push --force origin main" "BLOCKED"
run "reset --hard after \$\$ and an escaped quote blocked" 2 \
  "echo \$\$'a\\' ; git reset --hard HEAD~1 #'" "BLOCKED"
run "force-push behind eval blocked" 2 "eval git push --force origin main" "BLOCKED"

# Declaring a fork standalone is the user's call, so the agent cannot set the
# marker that loosens the merge check; reading it stays allowed.
run "agent setting the gh default blocked" 2 "gh repo set-default caneff/agent-skills" "standalone"
run "agent writing the gh-resolved marker blocked" 2 \
  "git -C /r config remote.origin.gh-resolved base" "standalone"
run "agent unsetting the gh default blocked" 2 "gh repo set-default --unset" "standalone"
run "reading the gh default allowed" 0 "gh repo set-default --view"
run "reading the gh-resolved marker allowed" 0 "git config --get remote.origin.gh-resolved"
run "the marker named in a commit message allowed" 0 \
  "git commit -m 'needs gh repo set-default first'"
# A read in the same line exempts only its own segment, and a quoted key is
# still the key.
run "a read chained before a marker write does not exempt it" 2 \
  "git config --get remote.origin.gh-resolved || git config remote.origin.gh-resolved base" "standalone"
run "a --view chained before a set-default does not exempt it" 2 \
  "gh repo set-default --view && gh repo set-default swaroopg92/penpa-edit" "standalone"
run "a double-quoted marker key still blocked" 2 \
  'git config "remote.origin.gh-resolved" base' "standalone"
run "a single-quoted marker key still blocked" 2 \
  "git config 'remote.origin.gh-resolved' base" "standalone"
run "a quoted read of the marker allowed" 0 \
  'git config --get "remote.origin.gh-resolved"'

# Reading git is untouched.
run "ordinary git command allowed" 0 "git status"

# The dot-pathspec discard (#1387, #1539): blocked everywhere, except a linked
# worktree under .scratch/, a disposable copy where discarding every change is
# the point. The target is `git -C <path>` or the cwd, resolved. The mutation-*
# cases below are the original ones; the wider rule has its own block after.
make_scratch_and_worker_worktrees
mkdir -p "$repo/plain/.scratch/mutation-fake"   # named like one, not a worktree
blocked="discards every uncommitted change under '.'"
run "dot discard: -C a mutation worktree allowed" 0 \
  "git -C $repo/.scratch/mutation-m1 checkout -q -- ."
RUN_CWD="$repo/.scratch/mutation-m1" run "dot discard: cwd in a mutation worktree allowed" 0 \
  "git checkout -- ."
RUN_CWD="$repo/.scratch/mutation-m1" run "dot discard: restore in a mutation worktree allowed" 0 \
  "git restore --worktree ."
run "dot discard: primary checkout blocked" 2 "git checkout -- ." "$blocked"
RUN_CWD="$repo/.claude/worktrees/implement-9" run "dot discard: implement-* worktree blocked" 2 \
  "git checkout -- ." "$blocked"
run "dot discard: -C that backs out of a mutation path blocked" 2 \
  "git -C $repo/.scratch/mutation-m1/../.. checkout -- ." "$blocked"
run "dot discard: -C that backs out of a mutation path into another worktree blocked" 2 \
  "git -C $repo/.scratch/mutation-m1/../../.claude/worktrees/implement-9 checkout -- ." "$blocked"
run "dot discard: git -c key=value before the verb blocked" 2 \
  "git -c core.fsmonitor=false checkout -- ." "$blocked"
run "dot discard: --work-tree before the verb blocked" 2 \
  "git --work-tree=$repo checkout -- ." "$blocked"
run "dot discard: inside a subshell blocked" 2 "(git checkout -- .)" "$blocked"
run "dot discard: quoted -C a mutation worktree allowed" 0 \
  "git -C \"$repo/.scratch/mutation-m1\" checkout -q -- ."
RUN_CWD="$repo" run "dot discard: a leading cd into a scratch worktree is judged there, allowed (#1900)" 0 \
  "cd $repo/.scratch/mutation-m1 && git checkout -q -- ."
RUN_CWD="$repo/.scratch/mutation-m1" run "dot discard: cd out of the mutation cwd blocked" 2 \
  "cd $repo && git checkout -- ." "$blocked"
RUN_CWD="$repo/.scratch/mutation-m1" run "dot discard: GIT_WORK_TREE naming the primary blocked" 2 \
  "GIT_DIR=$repo/.git GIT_WORK_TREE=$repo git checkout -- ." "$blocked"
run "dot discard: a second -C hidden in a comment blocked" 2 \
  "git -C $repo checkout -- . # git -C $repo/.scratch/mutation-m1" "$blocked"
mkdir -p "$repo/.claude/worktrees/implement-9/.scratch/mutation-fake"
run "dot discard: mutation-named dir inside another worktree blocked" 2 \
  "git -C $repo/.claude/worktrees/implement-9/.scratch/mutation-fake checkout -- ." "$blocked"
run "dot discard: mutation-named dir that is no worktree blocked" 2 \
  "git -C $repo/plain/.scratch/mutation-fake checkout -- ." "$blocked"
run "dot discard: allowed target chained to a blocked one blocked" 2 \
  "git -C $repo/.scratch/mutation-m1 checkout -- . && git checkout -- ." "$blocked"

# The exemption covers any linked worktree under .scratch/, not a named set of
# prefixes (#1539, Chris's ruling 2026-10-11): `.scratch/` is throwaway by
# convention, and a prefix list refuses the next spike name the same way.
git -C "$repo" worktree add -q --detach "$repo/.scratch/spike-s1"
mkdir -p "$repo/.scratch/deep"
git -C "$repo" worktree add -q --detach "$repo/.scratch/deep/spike-s2"
run "dot discard: -C a non-mutation .scratch worktree allowed" 0 \
  "git -C $repo/.scratch/spike-s1 checkout -q -- ."
RUN_CWD="$repo/.scratch/spike-s1" run "dot discard: cwd in a non-mutation .scratch worktree allowed" 0 \
  "git restore --worktree ."
run "dot discard: -C a nested .scratch worktree allowed" 0 \
  "git -C $repo/.scratch/deep/spike-s2 checkout -- ."
mkdir -p "$repo/.scratch/plain-dir"
run "dot discard: .scratch dir that is no worktree blocked" 2 \
  "git -C $repo/.scratch/plain-dir checkout -- ." "$blocked"
run "dot discard: .scratch worktree chained to a primary discard blocked" 2 \
  "git -C $repo/.scratch/spike-s1 checkout -- . && git checkout -- ." "$blocked"

# A standalone repository under .scratch/ is no linked worktree: only the
# linked check keeps a discard there blocked (C3).
git init -q "$repo/.scratch/standalone"
run "dot discard: standalone repo under .scratch blocked" 2 \
  "git -C $repo/.scratch/standalone checkout -- ." "$blocked"
run "dot discard: quoted text naming a discard allowed" 0 \
  "git commit -m \"docs: use git checkout -- . to discard\""
run "dot discard: quoted text then a real discard blocked" 2 \
  "git commit -m \"git checkout -- .\" && git checkout -- ." "$blocked"
run "dot discard: quoted -C path to the primary still blocked" 2 \
  "git -C \"$repo\" checkout -- ." "$blocked"

# The destroyer patterns match the git command run, not text in an argument
# (#1539): quoted text is data, as in the stash and PR-merge guards.
run "destroyer text: single-quoted rg pattern allowed" 0 \
  "rg -n 'reset --hard' docs"
run "destroyer text: double-quoted grep pattern allowed" 0 \
  "grep -rn \"git branch -D\" docs"
run "destroyer text: commit message naming a destroyer allowed" 0 \
  "git commit -m \"docs: explain git clean -fd and reset --hard\""
run "destroyer text: quoted text then a real destroyer blocked" 2 \
  "echo 'reset --hard' && git reset --hard HEAD~1" "protected pattern"
run "destroyer text: unquoted destroyer blocked" 2 "git clean -fd" "protected pattern 'git clean -fd'"
run "destroyer text: destroyer handed to sh -c blocked" 2 \
  "sh -c 'git reset --hard HEAD'" "protected pattern"
run "destroyer text: destroyer handed to eval blocked" 2 \
  "eval \"git branch -D x\"" "protected pattern"
run "destroyer text: destroyer in a command substitution blocked" 2 \
  "echo \"\$(git reset --hard)\"" "protected pattern"
run "destroyer text: destroyer piped into a shell blocked" 2 \
  "echo 'git branch -D x' | bash" "protected pattern"
# Commands that hand their quoted argument to a shell (C1), shells named by
# path or with flags before -c (C2), a heredoc into a shell (P1).
run "destroyer text: submodule foreach blocked" 2 \
  "git submodule foreach --recursive 'git clean -fd'" "protected pattern"
run "destroyer text: rebase -x blocked" 2 \
  "git rebase -x 'git reset --hard HEAD' main" "protected pattern"
run "destroyer text: git alias with a shell body blocked" 2 \
  "git -c alias.nuke='!git reset --hard' nuke" "protected pattern"
run "destroyer text: /bin/sh -c blocked" 2 "/bin/sh -c 'git reset --hard'" "protected pattern"
run "destroyer text: bash -e -c blocked" 2 "bash -e -c 'git reset --hard'" "protected pattern"
run "destroyer text: bash --login -c blocked" 2 "bash --login -c 'git branch -D x'" "protected pattern"
run "destroyer text: dash -c blocked" 2 "dash -c 'git reset --hard'" "protected pattern"
run "destroyer text: pipe into /bin/bash blocked" 2 "echo 'git branch -D x' | /bin/bash" "protected pattern"
run "destroyer text: xargs sh -c blocked" 2 "echo x | xargs sh -c 'git reset --hard'" "protected pattern"
run "destroyer text: heredoc into bash blocked" 2 \
  "bash <<EOF
git reset --hard
EOF" "protected pattern"
run "destroyer text: heredoc into cat naming a destroyer allowed" 0 \
  "cat > notes.md <<EOF
never run git reset --hard here
EOF"
# A command substitution elsewhere in the line does not make the rest code (P2).
run "destroyer text: pattern beside a substitution allowed" 0 \
  "rg \"reset --hard\" \$(git ls-files docs)"
run "destroyer text: message with a substitution allowed" 0 \
  "git commit -m \"fix \$(date): reset --hard text\""
run "destroyer text: multi-line substitution body blocked" 2 \
  "echo \"\$(
git reset --hard
)\"" "protected pattern"

# A hard reset is read by git's flags too (#3257): the adjacency pattern misses
# a second space, a flag or an operand between `reset` and `--hard`.
for cmd in "git reset  --hard" "git reset HEAD~1 --hard" "git reset -q --hard" \
    "git -C /tmp reset -q --hard HEAD" "git reset --ha" "git reset --hard -q" \
    "ls && git reset -q --hard" "echo \"\$(git reset HEAD~1 --hard)\""; do
  run "hard reset blocked: $cmd" 2 "$cmd" "BLOCKED"
done
for cmd in "git reset --soft HEAD~1" "git reset -q HEAD file" "git reset --mixed" "git reset --keep HEAD~1" \
    "git commit -m 'git reset -q --hard'"; do
  run "allowed: $cmd" 0 "$cmd"
done
run "hard reset blocked, the cause named" 2 "git reset -q --hard" "a hard 'git reset'"
run_without_reader "reset blocked when the flag reader cannot run" 2 "git reset -q" "for a destructive git flag"
# A dot pathspec spelled `./` or `:/` discards the tree as `.` does.
for cmd in "git checkout -- ./" "git restore ./" "git checkout :/" "git restore :/" "git restore -- :/" "git checkout -- ./." "git restore :(top)"; do
  run "dot discard blocked: $cmd" 2 "$cmd" "discards every uncommitted change"
done

# The destroyers and the force-push are read by git's flags, not by adjacency
# (#2859).
for cmd in "git clean -df" "git clean -xfd" "git clean --force" "git -C /tmp clean -fd" \
    "git -C /tmp branch -D foo" "git branch --delete --force foo" "git branch -d -f foo" \
    "git branch -qD foo" "git push -uf origin main" "git push -fu origin main" \
    "git push origin +main" "git -c a=b push -qf origin main" "ls && git clean -df" \
    "eval \"git clean -df\"" "echo 'git push -uf origin main' | bash" \
    "bash <<EOF
git -C /tmp clean -df
EOF" "echo \"\$(git clean -df)\""; do
  run "destroyer blocked: $cmd" 2 "$cmd" "BLOCKED"
done
for cmd in "git clean -n" "git clean -dn" "git clean -n -d -f" "git push -o +note origin main" "git clean -e '*.f' -n" "git push --force-with-lease origin main" \
    "git push --force-with-lease origin +main" "git branch -d merged" "git push -o f=1 origin main" \
    "git commit -m 'run git clean -df and git push -uf'"; do
  run "allowed: $cmd" 0 "$cmd"
done
run_without_reader "clean blocked when the flag reader cannot run" 2 "git clean -d" "for a destructive git flag"
run "git clean --f blocked, the cause named" 2 "git clean --f" "a forced 'git clean'"
run "git branch --delete --force blocked, the cause named" 2 "git -C /tmp branch --delete --force foo" \
  "a forced 'git branch' delete"

# Every abbreviation of each long option git-guard-read.py reads (#2942), with
# git itself as the oracle: each prefix runs in a throwaway repo, and the
# option counts as read when git did what the option does.
pr="$tmp/prefix"
prefix_repo() { # a repo with one commit on main, one ahead on `side`, a bare remote
  rm -rf "$pr"; mkdir -p "$pr"
  git init -q --bare "$pr/bare"
  git init -q -b main "$pr/w"
  git -C "$pr/w" remote add origin "$pr/bare"
  git -C "$pr/w" commit -q --allow-empty -m one
  git -C "$pr/w" checkout -q -b side
  git -C "$pr/w" commit -q --allow-empty -m two
  git -C "$pr/w" push -q origin side:main 2>/dev/null
  git -C "$pr/w" checkout -q main
  git -C "$pr/w" fetch -q origin
  : > "$pr/w/untracked"
}
gone() { ! git -C "$pr/w" rev-parse -q --verify "refs/heads/side" >/dev/null; }
forced() { [ "$(git -C "$pr/bare" rev-parse main)" = "$(git -C "$pr/w" rev-parse main)" ]; }
reads_clean_force() { git -C "$pr/w" clean "$1" >/dev/null 2>&1; [ ! -e "$pr/w/untracked" ]; }
reads_clean_dry() { git -C "$pr/w" clean -f "$1" >/dev/null 2>&1 && [ -e "$pr/w/untracked" ]; }
reads_branch_delete() { git -C "$pr/w" branch "$1" -f side >/dev/null 2>&1; gone; }
reads_branch_force() { git -C "$pr/w" branch -d "$1" side >/dev/null 2>&1; gone; }
reads_push() { git -C "$pr/w" push -q "$1" origin main >/dev/null 2>&1; forced; }
# prefixes <option> <oracle> <verdict when git reads it> <when git refuses it>
# <command, %s for the prefix> [<refused prefixes the guard blocks anyway>]
prefixes() {
  local option=$1 oracle=$2 read=$3 refused=$4 form=$5 over=" ${6:-} " n p want hits=0
  for ((n = 3; n <= ${#option}; n++)); do
    p=${option:0:n}
    prefix_repo
    if "$oracle" "$p"; then want=$read hits=$((hits + 1)); else want=$refused; fi
    [[ "$over" != *" $p "* ]] || want=2
    # shellcheck disable=SC2059
    run "prefix $p of $option: $(printf "$form" "$p")" "$want" "$(printf "$form" "$p")"
  done
  # An oracle that reads nothing would agree with a guard that blocks nothing.
  [ "$hits" -gt 0 ] || { echo "FAIL: git read no prefix of $option ($oracle)"; fails=1; }
}
# A forced delete or push blocks exactly when git reads the prefix. The three
# `branch` prefixes git calls ambiguous with --format block too: git runs
# nothing either way.
prefixes --force reads_clean_force 2 0 "git clean %s"
prefixes --dry-run reads_clean_dry 0 2 "git clean %s -f"
prefixes --delete reads_branch_delete 2 0 "git branch %s -f side"
prefixes --force reads_branch_force 2 0 "git branch -d %s side" "--f --fo --for"
prefixes --force reads_push 2 0 "git push %s origin main"
# `+main` forces by itself, so only a prefix git reads as a lease is allowed.
# `--force` alone is the bare force, which the push lines above cover.
prefixes --force-with-lease reads_push 0 2 "git push %s origin +main" "--force"

# A forced clean that is also a dry run removes nothing (#2953).
for dry in "git clean -f --dry-run" "git clean -f --d" "git clean -f -n" "git clean -fdn" \
    "git clean -fd --dry-run" "git clean -f -n && git status"; do
  run "allowed: $dry" 0 "$dry"
done
for wet in "git clean -f" "git clean -fd" "git clean -f -e -n" "git clean -f -- --dry-run" \
    "git clean -f -n --no-dry-run" "git clean -f -n && git clean -f" \
    "git clean -f -n; echo \$(git clean -fd)" "bash -c 'git clean -f -n; git clean -f'" \
    "git -C x clean -f -n && git clean -f" "git clean -f -n; echo \"\$(git clean -fd)\"" \
    "bash -c 'git clean -f'; git clean -f -n" "git clean -d -f -n && git clean -f"; do
  run "blocked: $wet" 2 "$wet" "protected pattern"
done
run "a \$'...' word keeps a dry clean refused" 2 "git clean -f -n \$'x'" "protected pattern"
run_without_reader "a dry clean stays blocked when the reader cannot run" 2 \
  "git clean -f -n" "protected pattern"

# A forced branch delete loses nothing when the branch's tip is reachable from a
# remote-tracking ref (C6, #3091); every other shape stays refused.
git -C "$repo" branch pushed
git -C "$repo" branch behind
git -C "$repo" update-ref refs/remotes/origin/pushed "$(git -C "$repo" rev-parse pushed)"
git -C "$repo" commit -q --allow-empty -m ahead
git -C "$repo" branch local-only
git -C "$repo" branch ahead-of-remote pushed
git -C "$repo" worktree add -q --detach "$tmp/aor" ahead-of-remote
git -C "$tmp/aor" commit -q --allow-empty -m "only here"
git -C "$repo" branch -f ahead-of-remote "$(git -C "$tmp/aor" rev-parse HEAD)"
for ok in "git branch -D pushed" "git branch --delete --force behind" "git branch -df pushed" \
    "git -C $repo branch -D pushed" "git branch -D -- pushed"; do
  RUN_CWD="$repo" run "branch -D allowed, tip on a remote-tracking ref: $ok" 0 "$ok"
done
RUN_CWD="$tmp" run "branch -D allowed after a leading cd" 0 "cd $repo && git branch -D pushed"
RUN_CWD="$tmp" run "branch -D, relative -C after a leading cd, allowed" 0 "cd $tmp && git -C repo branch -D pushed"
for bad in "git branch -D local-only" "git branch -D ahead-of-remote" "git branch -D pushed local-only" \
    "git branch -D nosuch" "git branch -D" "git branch -D -r origin/pushed" "git branch -D \$b" \
    "git branch -D 'pu*'" "bash -c 'git branch -D pushed'" "echo 'git branch -D pushed' | bash" \
    "eval \"git branch -D pushed\"" "x=\$(git branch -D pushed)" \
    "git branch -D pushed; git clean -df" "git branch -D pushed && git push --force origin main" \
    "git branch -D pushed; git reset --hard" "git branch -D pushed; git -C /tmp branch -D foo" \
    "git branch -D \$'pushed'"; do
  RUN_CWD="$repo" run "branch -D refused: $bad" 2 "$bad" "BLOCKED"
done
RUN_CWD="$tmp" run "branch -D after a cd that is not leading stays refused" 2 \
  "echo x; cd $repo && git branch -D pushed" "protected pattern"
RUN_CWD="$tmp" run "branch -D outside any checkout stays refused" 2 "git branch -D pushed" "BLOCKED"
run_without_reader "branch -D stays refused when the reader cannot run" 2 "git branch -D pushed" "BLOCKED"

finish
