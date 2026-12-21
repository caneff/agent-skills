#!/usr/bin/env bash
# The PR-create policy, and a fork's cached verdict and merge
# (git-guard-ownership-lib.sh), and the worker PR route
# (git-guard-worker-lib.sh).
# Run: bash flow/claude/hooks/git-guard-pr-create.test.sh
set -uo pipefail
# shellcheck source=git-guard-testlib.sh
. "$(dirname "${BASH_SOURCE[0]}")/git-guard-testlib.sh" || exit 1
export STUB_LOGIN=caneff STUB_OWNER=caneff

make_fork_fixtures

# `gh pr create` is gated on the PR's base: every repo the command names, and
# unless the create names its own, every repo gh could default to (each
# remote, a fork's parent, a set-default repo).
rm -rf "$XDG_CACHE_HOME"
RUN_CWD="$fork" run "owned fork: gh pr new, gh's alias, blocked" 2 \
  "gh pr new --title t" "! gh pr create"
RUN_CWD="$fork" run "owned fork: repo flag between pr and create naming the parent blocked" 2 \
  "gh pr --repo swaroopg92/penpa-edit create --title t" "! gh pr create"
RUN_CWD="$fork" run "owned fork: repo flag between pr and create naming the fork allowed" 0 \
  "gh pr -R caneff/penpa-edit create --title t"
RUN_CWD="$fork" run "owned fork: an owned --repo only inside the body text does not set the base" 2 \
  "gh pr create --title t --body 'use --repo caneff/penpa-edit'" "! gh pr create"
RUN_CWD="$fork" run "owned fork: gh pr create in a heredoc fed to sh blocked" 2 \
  $'sh <<EOF\ngh pr create --title t\nEOF' "BLOCKED"
RUN_CWD="$solo" run "owned non-fork: a quoted ; does not hide a foreign --repo" 2 \
  "gh pr create --title \"a; b\" --repo someone-else/x" "! gh pr create"
RUN_CWD="$solo" run "owned non-fork: an exported GH_REPO naming a foreign repo blocked" 2 \
  "export GH_REPO=someone-else/x; gh pr create --title t" "! gh pr create"
RUN_CWD="$solo" run "owned non-fork: a cd to a fork is judged by the fork's parent" 2 \
  "cd $fork && gh pr create --title t" "swaroopg92/penpa-edit"
git -C "$solo" remote add upstream https://github.com/swaroopg92/penpa-edit.git
RUN_CWD="$solo" run "owned non-fork with a foreign upstream remote: default base blocked" 2 \
  "gh pr create --title t" "swaroopg92/penpa-edit"
git -C "$solo" remote remove upstream
git -C "$solo" config remote.origin.gh-resolved swaroopg92/penpa-edit
RUN_CWD="$solo" run "owned non-fork whose gh set-default is foreign: default base blocked" 2 \
  "gh pr create --title t" "swaroopg92/penpa-edit"
git -C "$solo" config --unset remote.origin.gh-resolved
RUN_CWD="$fork" run "owned fork: gh pr create with the default base (parent) blocked" 2 \
  "gh pr create --title t --body b" "! gh pr create"
RUN_CWD="$fork" run "owned fork: the block names the parent base" 2 \
  "gh pr create --title t --body b" "swaroopg92/penpa-edit"
RUN_CWD="$fork" run "owned fork: gh pr create -R the owned fork allowed" 0 \
  "gh pr create -R caneff/penpa-edit --title t --body b"
RUN_CWD="$fork" run "owned fork: gh pr create --repo the parent blocked" 2 \
  "gh pr create --repo swaroopg92/penpa-edit --title t" "! gh pr create"
RUN_CWD="$fork" run "owned fork: an owned --repo on another command does not set the base" 2 \
  "gh pr view 1 --repo caneff/penpa-edit && gh pr create --title t" "! gh pr create"
RUN_CWD="$fork" run "owned fork: gh pr create handed to bash -c blocked" 2 \
  "bash -c 'gh pr create --title t'" "! gh pr create"
RUN_CWD="$fork" run "gh pr create named in a commit message allowed" 0 \
  "git commit -m \"docs: then run gh pr create\""

# One literal leading `cd <absolute path> &&` moves the base lookup to that
# checkout (#2374), whatever the session directory's own ownership is.
foreign="$tmp/foreign"
git init -q -b main "$foreign"
git -C "$foreign" remote add origin https://github.com/swaroopg92/penpa-edit.git
RUN_CWD="$foreign" run "leading cd to an owned checkout, create naming its repo, allowed" 0 \
  "cd $solo && gh pr create --repo caneff/solo --title t"
RUN_CWD="$foreign" run "leading cd to an owned checkout, no repo named, allowed from a foreign session dir" 0 \
  "cd $solo && gh pr create --title t"
RUN_CWD="$solo" run "leading cd to a foreign checkout, no repo named, blocked from an owned session dir" 2 \
  "cd $foreign && gh pr create --title t" "swaroopg92/penpa-edit"
RUN_CWD="$tmp" run "leading cd from a session directory that is no checkout, allowed" 0 \
  "cd $solo && gh pr create --title t"
RUN_CWD="$solo" run "a second literal cd is read in order, allowed" 0 \
  "cd $solo && cd $solo && gh pr create --title t"
accepted="cd <absolute path> && gh pr create --repo <owner>/<name>"
while IFS='|' read -r name cmd; do
  RUN_CWD="$solo" run "gh pr create refused: $name" 2 "$cmd" "$accepted"
done <<CASES
a cd after the first segment|true && cd $solo && gh pr create --title t
a relative cd|cd ../solo && gh pr create --title t
a pushd|pushd $solo && gh pr create --title t
a '..' in the cd path|cd $solo/../solo && gh pr create --title t
a variable in the cd path|cd \$D && gh pr create --title t
a substitution in the cd path|cd \$(pwd) && gh pr create --title t
a cd path that is no checkout|cd $tmp && gh pr create --title t
a cd path that does not exist|cd $tmp/nope && gh pr create --title t
a backgrounded cd chain|cd $solo && true & gh pr create --title t
CASES
# Naming the repo settles the base, not whose checkout gh runs in: a cd this
# guard cannot read could be into a worker workspace (#3067).
while IFS='|' read -r name cmd; do
  RUN_CWD="$solo" run "gh pr create naming its repo refused: $name" 2 "$cmd" "cannot tell where"
done <<CASES
a later cd|true && cd $foreign && gh pr create --repo caneff/solo --title t
a variable in the cd path|cd \$WT && gh pr create --repo caneff/solo --title t
a relative cd|cd ../solo && gh pr create --repo caneff/solo --title t
CASES
RUN_CWD="$solo" run "leading cd, then a shell handed a second cd: refused" 2 \
  "cd $solo && bash -c 'cd $foreign; gh pr create --title t'" "$accepted"
RUN_CWD="$solo" run "owned non-fork: a literal --repo with a variable elsewhere allowed" 0 \
  'gh pr create --repo caneff/solo --body-file "$f" --title t'
RUN_CWD="$solo" run "leading cd, a quoted & and a 2>&1 redirect stay allowed" 0 \
  "cd $solo && gh pr create --title 'a & b' 2>&1"
export STUB_LOGIN=
rm -rf "$XDG_CACHE_HOME"
RUN_CWD="$solo" run "leading cd, ownership lookup failed: blocked" 2 \
  "cd $solo && gh pr create --title t" "could not verify ownership"
export STUB_LOGIN=caneff
# An expansion in the repo the create names could be any repo (#2374).
while IFS='|' read -r name cmd; do
  RUN_CWD="$solo" run "gh pr create refused: $name" 2 "$cmd" "shell expansion"
done <<'CASES'
a variable as --repo|gh pr create --repo $R --title t
a quoted variable as --repo|gh pr create --repo "$R" --title t
a variable in --repo behind an owned owner|gh pr create --repo=caneff/$R --title t
a substitution as -R|gh pr create -R $(cat r) --title t
a variable --repo after a quoted ;|gh pr create --title "a; b" --repo "${R}" --title t
a variable in an exported GH_REPO|export GH_REPO=$R; gh pr create --title t
a variable --repo after a quoted ; and $|gh pr create --title "fix: $X; y" --repo $R
a quoted flag name|gh pr create "--repo" $R --title t
CASES
for cmd in $'gh pr create --body "a\nb" --repo $R' \
  $'gh pr create --body "$(cat <<\'EOF\'\nbody\nEOF\n)" --repo $R' \
  $'gh pr create --repo \\\n  $R'; do
  RUN_CWD="$solo" run "gh pr create refused: a variable --repo across lines: ${cmd//$'\n'/ / }" 2 \
    "$cmd" "shell expansion"
done

# A non-fork owned repo is unchanged: push and PR both allowed.
RUN_CWD="$solo" run "owned non-fork: push allowed" 0 "git push origin main"
RUN_CWD="$solo" run "owned non-fork: gh pr create allowed" 0 "gh pr create --title t --body b"

# The cache keys a verdict on the slug it judged: an owned verdict on the fork
# (from the pushes above) must never clear its parent, as a PR base or a
# merge, when gh is down.
rm -rf "$XDG_CACHE_HOME"
RUN_CWD="$fork" run "owned fork: push earns a cached verdict" 0 "git push origin master"
export STUB_LOGIN=
RUN_CWD="$fork" run "owned fork, gh down: cached push verdict still allows the push" 0 "git push origin master"
RUN_CWD="$fork" run "owned fork, gh down: the fork's verdict does not clear a PR to its parent" 2 \
  "gh pr create --title t" "BLOCKED"
RUN_CWD="$fork" run "owned fork, gh down: the fork's verdict does not clear a merge on its parent" 2 \
  "gh pr merge 3 --squash" "BLOCKED"
# An entry written under the old fork->parent rule holds the parent, not its
# own slug: someone else's fork of an owned repo was cached as owned. It must
# be re-asked, not trusted.
mkdir -p "$XDG_CACHE_HOME/claude-git-guard"
printf 'caneff/solo\n' > "$XDG_CACHE_HOME/claude-git-guard/someone-else@fork"
git -C "$fork" remote add theirs https://github.com/someone-else/fork.git
RUN_CWD="$fork" run "old fork->parent cache entry does not clear a push to the fork" 2 \
  "git push theirs master" "BLOCKED"
export STUB_LOGIN=caneff
RUN_CWD="$fork" run "someone else's fork of an owned repo: push blocked" 2 \
  "git push theirs master" "someone-else/fork"
# A merge judges origin's base, a fork's parent, except a standalone fork
# (flow/claude/WORKFLOW.md § Gate 1). Here origin is made the gh default (#1716),
# so origin decides.
notmine="merges a PR on a repo you don't own."
rm -rf "$XDG_CACHE_HOME"
RUN_CWD="$fork" run "fork without the gh-default marker: merge judged as the parent's" 2 \
  "gh pr merge 12 --squash" "$notmine"
git -C "$fork" config remote.origin.gh-resolved base
RUN_CWD="$fork" run "standalone fork: merge allowed" 0 "gh pr merge 12 --squash"
RUN_CWD="$fork" run "standalone fork: a merge naming the parent still blocked" 2 \
  "gh pr merge 12 --repo swaroopg92/penpa-edit --squash" "$notmine"
RUN_CWD="$fork" run "standalone fork: a push to the parent still blocked" 2 \
  "git push upstream master" "swaroopg92/penpa-edit"
git -C "$fork" config --unset remote.origin.gh-resolved
RUN_CWD="$fork" run "marker removed: merge judged as the parent's again" 2 \
  "gh pr merge 12 --squash" "$notmine"
git -C "$fork" config remote.upstream.gh-resolved base
RUN_CWD="$fork" run "gh default on another remote is not the marker" 2 \
  "gh pr merge 12 --squash" "$notmine"
git -C "$fork" config --unset remote.upstream.gh-resolved
# gh stores a non-remote default as its slug: origin defaulting to the parent
# sends the merge to the parent, so only `base` is the marker.
git -C "$fork" config remote.origin.gh-resolved swaroopg92/penpa-edit
RUN_CWD="$fork" run "origin's gh default naming the parent is not the marker" 2 \
  "gh pr merge 12 --squash" "$notmine"
git -C "$fork" config --unset remote.origin.gh-resolved
# A worker's PR goes through implement/pr_tail.py, which holds the Door check
# (#3067): a bare create is refused in a worker workspace.
rm -rf "$XDG_CACHE_HOME"
git -C "$solo" commit -q --allow-empty -m init
wt="$solo/.claude/worktrees/agent-1"
git -C "$solo" worktree add -q -b topic "$wt"
agywt="$tmp/home/.gemini/antigravity-cli/worktrees/solo/agent-2"
git -C "$solo" worktree add -q -b topic-agy "$agywt"
RUN_CWD="$wt" run "worker workspace: bare gh pr create refused, naming pr_tail.py" 2 \
  "gh pr create --title t --body b" "implement/pr_tail.py --title"
RUN_CWD="$wt" run "worker workspace: a create naming its repo is refused too" 2 \
  "gh pr create --repo caneff/solo --title t" "implement/pr_tail.py"
RUN_CWD="$wt" run "worker workspace: gh pr new refused" 2 \
  "gh pr new --title t" "implement/pr_tail.py"
RUN_CWD="$agywt" run "agy worker workspace: bare create refused" 2 \
  "gh pr create --title t" "implement/pr_tail.py"
RUN_CWD="$wt" run "worker session: a cd out of the worktree does not clear the create" 2 \
  "cd $solo && gh pr create --title t" "implement/pr_tail.py"
RUN_CWD="$solo" run "leading cd into a worker workspace: refused" 2 \
  "cd $wt && gh pr create --title t" "implement/pr_tail.py"
git -C "$solo" switch -q -c implement-3067
RUN_CWD="$solo" run "implement-<n> branch: bare create refused" 2 \
  "gh pr create --title t" "implement/pr_tail.py"
git -C "$solo" switch -q -c implement-3067-notes
RUN_CWD="$solo" run "a branch only starting implement-<n>: create allowed" 0 \
  "gh pr create --title t"
git -C "$solo" switch -q main
RUN_CWD="$wt" run "worker workspace: the pr_tail.py call is allowed" 0 \
  "python3 ~/.agents/skills/implement/pr_tail.py --title t --ticket 3067"
RUN_CWD="$wt" run "worker workspace: gh pr create named in a commit message allowed" 0 \
  "git commit -m \"docs: then run gh pr create\""
RUN_CWD="$wt" run "worker workspace: a foreign base is still the ownership refusal" 2 \
  "gh pr create --repo swaroopg92/penpa-edit --title t" "a repo you don't own"
unset STUB_REPOS
export STUB_LOGIN=caneff STUB_OWNER=caneff

finish
