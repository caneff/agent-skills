#!/usr/bin/env bash
# A forced `git worktree remove` is allowed only when nothing is lost (#2491,
# git-guard-destroyers-lib.sh).
# Run: bash flow/claude/hooks/git-guard-worktree-remove.test.sh
set -uo pipefail
# shellcheck source=git-guard-testlib.sh
. "$(dirname "${BASH_SOURCE[0]}")/git-guard-testlib.sh" || exit 1
export STUB_LOGIN=caneff STUB_OWNER=caneff

printf 'one\n' > "$repo/tracked"
git -C "$repo" add tracked
git -C "$repo" commit -q -m init
wts="$repo/.claude/worktrees"
mkdir -p "$wts" "$repo/.scratch"
for name in clean dirty untracked both "with space"; do
  git -C "$repo" worktree add -q --detach "$wts/$name"
done
printf 'two\n' > "$wts/dirty/tracked"
printf 'new\n' > "$wts/untracked/new"
printf 'two\n' > "$wts/both/tracked"
printf 'new\n' > "$wts/both/new1"
printf 'new\n' > "$wts/both/new2"
printf 'two\n' > "$wts/with space/tracked"
git -C "$repo" worktree add -q --detach "$repo/.scratch/spike"
printf 'two\n' > "$repo/.scratch/spike/tracked"

line="! git worktree remove --force $wts/dirty"
run "dirty worktree refused with the line to run" 2 "git worktree remove --force $wts/dirty" "$line"
run "relative path resolves from the cwd" 2 "git worktree remove --force .claude/worktrees/dirty" "$line"
run "untracked-only worktree refused" 2 "git worktree remove --force $wts/untracked" \
  "! git worktree remove --force $wts/untracked"
run "the refusal counts changed and untracked paths" 2 "git worktree remove --force $wts/both" \
  "1 changed and 2 untracked"
git -C "$repo" config status.showUntrackedFiles no
run "untracked files count whatever status.showUntrackedFiles says" 2 \
  "git worktree remove --force $wts/untracked" "1 untracked"
git -C "$repo" config --unset status.showUntrackedFiles
run "a path with a space is judged, and quoted in the line" 2 \
  "git worktree remove --force '$wts/with space'" "! git worktree remove --force $wts/with\\ space"

run "clean worktree allowed" 0 "git worktree remove --force $wts/clean"
run "dirty worktree under .scratch/ allowed" 0 "git worktree remove --force $repo/.scratch/spike"
run "no force flag is git's own refusal, allowed" 0 "git worktree remove $wts/dirty"
run "adding a worktree allowed" 0 "git worktree add -f $wts/other"

for form in "-f $wts/dirty" "--force --force $wts/dirty" "-ff $wts/dirty" "--forc $wts/dirty" \
            "$wts/dirty --force" "-f -- $wts/dirty"; do
  run "judged alike: remove $form" 2 "git worktree remove $form" "$line"
done
run "git -C form judged, path relative to -C" 2 "git -C $repo worktree remove --force .claude/worktrees/dirty" "$line"
RUN_CWD="$tmp" run "git -C from outside a checkout judged" 2 "git -C $repo worktree remove -f $wts/dirty" "$line"
RUN_CWD="$tmp" run "git -C from outside a checkout, clean, allowed" 0 "git -C $repo worktree remove -f $wts/clean"
RUN_CWD="$tmp" run "leading cd, relative path" 2 "cd $repo && git worktree remove -f .claude/worktrees/dirty" "$line"
run "chained after another command" 2 "git status; git worktree remove -f $wts/dirty && ls" "$line"
run "behind env and a path to git" 2 "env FOO=1 /usr/bin/git worktree remove -f $wts/dirty" "$line"
run "one clean target does not vouch for a later dirty one" 2 \
  "git worktree remove -f $wts/clean && git worktree remove -f $wts/dirty" "$line"

# What cannot be read is refused, never taken for clean.
unread="cannot tell that nothing would be lost"
run "a path that does not exist" 2 "git worktree remove -f $wts/nope" "$unread"
run "a directory that is no worktree" 2 "git worktree remove -f $repo/.claude" "$unread"
run "the main working tree" 2 "git worktree remove -f $repo" "$unread"
run "a variable in the path" 2 'git worktree remove -f "$WT"' "$unread"
run "a substitution as the path" 2 'git worktree remove -f $(cat p)' "$unread"
run "a glob in the path" 2 "git worktree remove -f $wts/cle*" "$unread"
run "a ~ path" 2 "git worktree remove -f ~/x" "$unread"
run "a cd the guard cannot follow" 2 "true && cd $repo && git worktree remove -f $wts/clean" "$unread"
run "targets fed by xargs" 2 "echo $wts/dirty | xargs git worktree remove -f" "$unread"
run "env -C moves git" 2 "env -C $repo git worktree remove -f .claude/worktrees/clean" "$unread"
run "handed to bash -c" 2 "bash -c 'git worktree remove -f $wts/dirty'" "$unread"
run "handed to eval" 2 "eval 'git worktree remove --force $wts/dirty'" "$unread"
run "in a substitution" 2 "echo \"\$(git worktree remove -f $wts/dirty)\"" "$unread"
run "a heredoc into a shell" 2 $'bash <<EOF\ngit worktree remove -f x\nEOF' "$unread"
# A `git status` that fails is not a clean tree.
git -C "$repo" worktree add -q --detach "$wts/broken"
printf 'junk' > "$(git -C "$wts/broken" rev-parse --absolute-git-dir)/index"
run "a failed git status" 2 "git worktree remove -f $wts/broken" "$unread"

# A removal the finder could miss is still a removal (C1, C2).
run "find -exec runs it" 2 "find $wts -maxdepth 0 -exec git worktree remove --force {} \;" "$unread"
run "find -execdir runs it" 2 "find $wts -maxdepth 0 -execdir git worktree remove -f $wts/clean +" "$unread"
run "an expanded verb" 2 "R=remove; git worktree \$R -f $wts/dirty" "$unread"
run "an expanded subcommand" 2 "W=worktree; git \$W remove -f $wts/dirty" "$unread"
run "a defaulted subcommand" 2 "git \${V:-worktree} remove -f $wts/dirty" "$unread"

# git looks a relative name up among its worktrees before reading it as a path,
# so ./dirty that belongs to another repo is not what git removes (C3).
other="$tmp/other"
git init -q -b main "$other"
git -C "$other" commit -q --allow-empty -m init
git -C "$other" worktree add -q --detach "$repo/dirty"
run "another repo's worktree does not vouch for this one's" 2 "git worktree remove -f dirty" "$unread"
git -C "$other" worktree remove "$repo/dirty"

# Each of these exists and reads clean, so only its own check refuses it (C4, C5).
RUN_CWD="$tmp" run "a path relative to -C, from another cwd" 2 \
  "git -C $repo worktree remove -f .claude/worktrees/dirty" "$line"
git -C "$repo" worktree add -q --detach "$wts/clean[1]"
run "a clean worktree whose name the shell would glob" 2 \
  "git worktree remove -f $wts/clean[1]" "the shell expands"
mkdir "$wts/clean/sub"
run "a directory inside a clean worktree" 2 "git worktree remove -f $wts/clean/sub" "$unread"
rmdir "$wts/clean/sub"
run "an unreadable target still gets its line (P1)" 2 "git worktree remove -f $wts/nope" \
  "! git worktree remove --force $wts/nope"

# Only the command is matched, never quoted text.
run "commit message quoting it allowed" 0 "git commit -m 'git worktree remove --force $wts/dirty'"
run "grep pattern quoting it allowed" 0 "rg -n \"git worktree remove --force\" flow"
run "heredoc body naming it allowed" 0 $'cat > notes <<EOF\ngit worktree remove --force x\nEOF'

# A finder that cannot run is not an answer of "no forced removal".
printf '#!/bin/sh\necho boom >&2\nexit 1\n' > "$stubdir/python3"; chmod +x "$stubdir/python3"
run "a broken python3 blocks" 2 "git worktree remove $wts/clean" "could not scan"
run "and says why" 2 "git worktree remove $wts/clean" "exited 1): boom"
rm "$stubdir/python3"

finish
