#!/usr/bin/env bash
# Skipping the git hooks is refused (git-guard-destroyers-lib.sh, which asks
# footgun_hook_bypass.py).
# Run: bash flow/claude/hooks/git-guard-hook-bypass.test.sh
set -uo pipefail
# shellcheck source=git-guard-testlib.sh
. "$(dirname "${BASH_SOURCE[0]}")/git-guard-testlib.sh" || exit 1
export STUB_LOGIN=caneff STUB_OWNER=caneff
git -C "$repo" commit -q --allow-empty -m init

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
for cmd in "restore f" "bisect start HEAD HEAD~1" "submodule update" "merge topic" "pull" "rebase main" "am p.mbox" "cherry-pick abc" "revert HEAD" \
    "checkout -b x" "switch x" "clone u d" "worktree add ../w" "gc --auto" "send-email p" "p4 submit"; do
  run "bypass: -c core.hooksPath on '$cmd' blocked" 2 "git -c core.hooksPath=/dev/null $cmd" "$bypass"
done
run "bypass: exported override before a merge blocked" 2 "export GIT_CONFIG_PARAMETERS=\"'core.hooksPath=/dev/null'\"; git merge topic" "$bypass"
run "bypass: attached -c core.hooksPath blocked" 2 "git -ccore.hooksPath=/dev/null commit -m x" "$bypass"
run "bypass: attached -c alias blocked" 2 "git -calias.x='commit --no-verify' x" "$bypass"
run "bypass: merge --no-verify names the alternatives" 2 "git merge --no-verify topic" "git merge --no-commit"
run "bypass: merge hooksPath names the alternatives" 2 "git -c core.hooksPath=/dev/null merge topic" "git merge --no-edit"
# An override reaches an alias's expansion, so the alias is judged with it.
run "bypass: override carried into an alias" 2 "git -c core.hooksPath=/dev/null -c alias.m=merge m topic" "$bypass"
run "bypass: override carried into a shell alias" 2 "git -c core.hooksPath=/dev/null -c 'alias.m=!git merge topic' m" "$bypass"
run "bypass: exported override carried into an alias" 2 "export GIT_CONFIG_PARAMETERS=\"'core.hooksPath=/dev/null'\"; git -c alias.ci=commit ci -m x" "$bypass"
run "bypass: override with a read alias allowed" 0 "git -c core.hooksPath=/dev/null -c alias.l=log l"
RUN_FORBID="git merge --no-commit" run "bypass: a commit refusal leaves the merge advice out" 2 "git commit --no-verify -m x" "$bypass"
run "bypass: exported override names the merge alternatives" 2 "export GIT_CONFIG_PARAMETERS=\"'core.hooksPath=/dev/null'\"; git merge topic" "git merge --no-commit"
run "bypass: merge --no-commit allowed" 0 "git merge --no-commit topic"
run "bypass: another -c setting on commit allowed" 0 "git -c core.editor=true commit -m y"
run "bypass: -c core.hooksPath on a read allowed" 0 "git -c core.hooksPath=/dev/null log -1"
run "bypass: -c core.hooksPath on worktree list allowed" 0 "git -c core.hooksPath=/dev/null worktree list"

# A tokenizer that cannot run is not an answer of "no bypass".
printf '#!/bin/sh\nexit 1\n' > "$tmp/bin/python3"; chmod +x "$tmp/bin/python3"
run "bypass: a broken python3 blocks" 2 "git log -n 3" "could not scan"
rm "$tmp/bin/python3"

finish
