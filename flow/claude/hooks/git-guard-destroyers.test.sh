#!/usr/bin/env bash
# Tree and history discards, stash, hook skipping, gh default and force-push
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
mkdir -p "$repo/.scratch" "$repo/.claude/worktrees"
git -C "$repo" worktree add -q --detach "$repo/.scratch/mutation-m1"
git -C "$repo" worktree add -q --detach "$repo/.claude/worktrees/implement-9"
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

# `git stash` in a linked worker worktree (#1529): the stash stack is shared
# with the primary checkout and every other worktree, so a worker's push or pop
# lands on, or takes, another session's entry. The primary checkout keeps its
# stash; read-only verbs and the apply/drop pair stay allowed everywhere.
wt="$repo/.claude/worktrees/implement-9"
for cmd in "git stash" "git stash push" "git stash push -u -m tag" "git stash save wip" \
           "git stash pop" "git stash -u" "git stash --include-untracked" \
           "git -C $wt stash" "git -c core.x=y stash pop" "git add -A && git stash"; do
  RUN_CWD="$wt" run "stash: '$cmd' in a worker worktree blocked" 2 "$cmd" "git stash"
done
run "stash: -C a worker worktree from the primary blocked" 2 "git -C $wt stash push" "BLOCKED"
RUN_CWD="$wt" run "stash: the message hands off, naming a WIP commit" 2 "git stash" "WIP commit"
RUN_CWD="$wt" run "stash: cd out of the worker cwd blocked, unresolved" 2 "cd /tmp && git stash" "BLOCKED"
RUN_CWD="$wt" run "stash: -C the primary from a worker cwd allowed" 0 "git -C $repo stash"
for cmd in "git stash list" "git stash show -p" "git stash apply stash@{0}" "git stash drop stash@{0}"; do
  RUN_CWD="$wt" run "stash: '$cmd' in a worker worktree allowed" 0 "$cmd"
done
RUN_CWD="$wt" run "stash: words in a commit message allowed" 0 'git commit -m "no git stash pop here"'
RUN_CWD="$wt" run "stash: grep for the verb allowed" 0 "grep -n 'git stash' flow/x.sh"
# Each stash segment is judged by its own target, not the first stash segment's
# (P1/C1): a read-only first segment aimed at the primary must not vouch for
# a later push aimed at a worktree.
RUN_CWD="$wt" run "stash: chain, primary list then cwd pop blocked" 2 \
  "git -C $repo stash list && git stash pop" "linked worktree"
RUN_CWD="$wt" run "stash: chain on separate lines blocked" 2 \
  "git -C $repo stash list
git stash push" "linked worktree"
run "stash: chain, primary list then -C worktree push blocked" 2 \
  "git -C $repo stash list ; git -C $wt stash push" "linked worktree"
run "stash: chain of primary-only stash segments allowed" 0 \
  "git -C $repo stash list && git -C $repo stash push -u"
# A target the hook cannot resolve is refused, from the primary too (C2, S1),
# and the message names that cause, not a linked worktree.
unres="cannot tell which checkout"
RUN_FORBID="from a linked worktree" run "stash: unresolved -C path blocked, cause named" 2 \
  "git -C $repo/.claude/worktrees/nope stash pop" "$unres"
run "stash: -C a shell variable blocked, cause named" 2 \
  'W=x; git -C "$W" stash pop' "$unres"
RUN_FORBID="from a linked worktree" run "stash: a cd that is not leading blocked, cause named" 2 \
  "git status && cd $repo && git stash" "a cd or pushd"
run "stash: a leading cd to the primary allowed (#1900)" 0 "cd $repo && git stash"
RUN_CWD="$repo" run "stash: a leading cd into a worker worktree blocked (#1900)" 2 \
  "cd $wt && git stash" "linked worktree"
RUN_FORBID="from a linked worktree" run "stash: GIT_DIR from the primary blocked, cause named" 2 \
  "GIT_DIR=$repo/.git git stash push" "GIT_DIR-style"
RUN_FORBID="from a linked worktree" run "stash: comment from the primary blocked, cause named" 2 \
  "git stash push # note" "a '#'"
RUN_FORBID="from a linked worktree" run "stash: second -C from the primary blocked, cause named" 2 \
  "git -C $repo -C $wt stash push" "more than one -C"
# The stack-changing verbs outside the four the ticket names (C4).
for cmd in "git stash clear" "git stash branch b" "git stash store abc"; do
  RUN_CWD="$wt" run "stash: '$cmd' in a worker worktree blocked" 2 "$cmd" "linked worktree"
done
RUN_CWD="$wt" run "stash: the hand-off names untracked files" 2 "git stash -u" "untracked"
run "stash: push in the primary checkout allowed" 0 "git stash push -u -m tag"
RUN_CWD="$repo/.scratch/mutation-m1" run "stash: push in a mutation worktree blocked" 2 "git stash push" "BLOCKED"

# Git hook bypass (#2421): the commit-identity guard is a git hook, and one
# flag skips it.
bypass="skips the git hooks"
run "bypass: commit --no-verify blocked" 2 "git commit --no-verify -m x" "$bypass"
run "bypass: push --no-verify blocked" 2 "git push --no-verify origin main" "$bypass"
run "bypass: abbreviated --no-veri blocked" 2 "git commit --no-veri -m x" "$bypass"
run "bypass: quoted flag blocked" 2 "git commit '--no-verify' -m x" "$bypass"
run "bypass: commit -n blocked" 2 "git commit -n -m x" "$bypass"
run "bypass: -n in a cluster blocked" 2 "git -C /x commit -anm 'note'" "$bypass"
run "bypass: -n after the message blocked" 2 "git commit -m 'note' -n" "$bypass"
run "bypass: commit -n after && blocked" 2 "git add -A && git commit -n -m x" "$bypass"
run "bypass: commit -n in bash -c blocked" 2 "bash -c 'git commit -n -m x'" "$bypass"
run "bypass: commit -n in eval blocked" 2 "eval 'git commit -n -m x'" "$bypass"
run "bypass: commit -n in a substitution blocked" 2 'echo "$(git commit -n -m x)"' "$bypass"
run "bypass: commit -n in a heredoc into a shell blocked" 2 $'bash <<EOF\ngit commit -n -m x\nEOF' "$bypass"
run "bypass: -c core.hooksPath on commit blocked" 2 "git -c core.hooksPath=/dev/null commit -m x" "$bypass"
run "bypass: -c core.hooksPath on push blocked" 2 "git -c 'CORE.HOOKSPATH=' push origin main" "$bypass"
run "bypass: --config-env core.hooksPath blocked" 2 "git --config-env=core.hooksPath=NOHOOKS commit -m x" "$bypass"
run "bypass: GIT_CONFIG_KEY override blocked" 2 "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null git commit -m x" "$bypass"
run "bypass: exported GIT_CONFIG_PARAMETERS blocked" 2 "export GIT_CONFIG_PARAMETERS=\"'core.hooksPath=/dev/null'\"; git push origin main" "$bypass"
run "bypass: writing core.hooksPath blocked" 2 "git config core.hooksPath /dev/null && git commit -m x" "$bypass"
run "bypass: push -n is a dry run, allowed" 0 "git push -n origin main"
run "bypass: -n as an attached message allowed" 0 "git commit -mnote"
run "bypass: the flag named in a message allowed" 0 "git commit -m 'refuse --no-verify and core.hooksPath'"
run "bypass: -n as a message value allowed" 0 "git commit -m -n"
run "bypass: searching for the flag allowed" 0 "rg -n -e '--no-verify|core.hooksPath' flow"
run "bypass: git log -n allowed" 0 "git log -n 3 --grep commit"
run "bypass: another command's -n allowed" 0 "git commit -m x && head -n 3 f"
run "bypass: reading core.hooksPath allowed" 0 "git config --get core.hooksPath"
run "bypass: unsetting core.hooksPath allowed" 0 "git config --unset core.hooksPath"
run "bypass: a heredoc naming the flag allowed" 0 $'cat > f <<EOF\ngit commit --no-verify\nEOF'
run "bypass: partly quoted flag blocked" 2 'git commit --no-ver"ify" -m x' "$bypass"
run "bypass: quoted -n blocked" 2 'git commit -"n" -m x' "$bypass"
run "bypass: partly quoted hooksPath blocked" 2 'git -c core.hooks"Path"=/dev/null commit -m x' "$bypass"
run "bypass: escaped flag blocked" 2 'git commit --no-ver\ify -m x' "$bypass"
run "bypass: git.exe blocked" 2 "git.exe commit --no-verify -m x" "$bypass"
run "bypass: merge --no-verify blocked" 2 "git merge --no-verify topic" "$bypass"
run "bypass: a -c alias blocked" 2 "git -c alias.ci='commit -n' ci -m x" "$bypass"
run "bypass: a shell -c alias blocked" 2 "git -c 'alias.p=!git push --no-verify' p" "$bypass"
run "bypass: writing an alias blocked" 2 "git config alias.ci 'commit --no-verify'" "$bypass"
run "bypass: config set subcommand blocked" 2 "git config set core.hooksPath /dev/null" "$bypass"
run "bypass: log -S for the flag allowed" 0 "git log -S '--no-verify'"
run "bypass: grep -e for the flag allowed" 0 "git grep -n -e '--no-verify'"
run "bypass: a read with a value pattern allowed" 0 "git config --get core.hooksPath husky"
run "bypass: config get subcommand allowed" 0 "git config get core.hooksPath --show-origin"
run "bypass: -n after a long option that takes it allowed" 0 "git commit --message -n"
run "bypass: an ordinary alias allowed" 0 "git config alias.st 'status -sb'"
# core.hooksPath is read on every verb that runs a hook (#2857), and `-c` also
# with its value attached.
for cmd in "merge topic" "pull" "rebase main" "am p.mbox" "cherry-pick abc" "revert HEAD" \
    "checkout -b x" "switch x" "clone u d" "worktree add ../w" "gc --auto" "send-email p" "p4 submit"; do
  run "bypass: -c core.hooksPath on '$cmd' blocked" 2 "git -c core.hooksPath=/dev/null $cmd" "$bypass"
done
run "bypass: exported override before a merge blocked" 2 "export GIT_CONFIG_PARAMETERS=\"'core.hooksPath=/dev/null'\"; git merge topic" "$bypass"
run "bypass: attached -c core.hooksPath blocked" 2 "git -ccore.hooksPath=/dev/null commit -m x" "$bypass"
run "bypass: attached -c alias blocked" 2 "git -calias.x='commit --no-verify' x" "$bypass"
run "bypass: merge --no-verify names the alternatives" 2 "git merge --no-verify topic" "git merge --no-commit"
run "bypass: merge hooksPath names the alternatives" 2 "git -c core.hooksPath=/dev/null merge topic" "git merge --no-edit"
run "bypass: merge --no-commit allowed" 0 "git merge --no-commit topic"
run "bypass: another -c setting allowed" 0 "git -c user.email=x@y.invalid log"
run "bypass: -c core.hooksPath on a read allowed" 0 "git -c core.hooksPath=/dev/null log -1"
run "bypass: -c core.hooksPath on worktree list allowed" 0 "git -c core.hooksPath=/dev/null worktree list"

# A tokenizer that cannot run is not an answer of "no bypass".
printf '#!/bin/sh\nexit 1\n' > "$tmp/bin/python3"; chmod +x "$tmp/bin/python3"
run "bypass: a broken python3 blocks" 2 "git log -n 3" "could not scan"
rm "$tmp/bin/python3"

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
reads_push_force() { git -C "$pr/w" push -q "$1" origin main >/dev/null 2>&1; forced; }
reads_push_lease() { git -C "$pr/w" push -q "$1" origin main >/dev/null 2>&1; forced; }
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
prefixes --force reads_push_force 2 0 "git push %s origin main"
# `+main` forces by itself, so only a prefix git reads as a lease is allowed.
# `--force` alone is the bare force, which the push lines above cover.
prefixes --force-with-lease reads_push_lease 0 2 "git push %s origin +main" "--force"

finish
