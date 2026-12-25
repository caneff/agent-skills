#!/usr/bin/env bash
set -uo pipefail
# shellcheck source=git-guard-testlib.sh
. "$(dirname "${BASH_SOURCE[0]}")/git-guard-testlib.sh" || exit 1
export STUB_LOGIN=caneff STUB_OWNER=caneff

export STUB_LOGIN=caneff STUB_OWNER=caneff
run "owned repo: push code to default branch allowed" 0 "git push origin main"
run "owned repo: force-with-lease allowed" 0 "git push --force-with-lease origin main"

rm -rf "$XDG_CACHE_HOME"
export STUB_LOGIN=caneff STUB_OWNER=CANEFF
run "checkout owned when repo-view owner case differs from login" 0 "git push origin main"
export STUB_LOGIN=caneff STUB_OWNER=caneff

export STUB_LOGIN= STUB_OWNER=
run "cached owned verdict survives gh failing" 0 "git push origin main"

rm -rf "$XDG_CACHE_HOME"
export STUB_LOGIN=caneff STUB_OWNER=someone-else
run "unowned repo: push blocked, hands the user the line" 2 "git push origin main" "gh pr create"

rm -rf "$XDG_CACHE_HOME"
export STUB_LOGIN= STUB_OWNER=
run "ownership lookup failure blocks" 2 "git push origin main" "BLOCKED"

rm -rf "$XDG_CACHE_HOME"
export STUB_LOGIN= STUB_OWNER= STUB_ERR="boom: network unreachable"
RUN_FORBID="you don't own" run "gh failure with no cache names the verify failure, with gh's error" 2 \
  "git push origin main" "could not verify ownership of caneff/agent-skills (gh: boom: network unreachable)"
unset STUB_ERR
export STUB_LOGIN=caneff STUB_OWNER=someone-else
rm -rf "$XDG_CACHE_HOME"
RUN_FORBID="could not verify" run "foreign origin prints the not-owned line, no hedge" 2 "git push origin main" "pushing to a repo you don't own."

export STUB_LOGIN=caneff STUB_OWNER=caneff
rm -rf "$XDG_CACHE_HOME"
RUN_CWD="$tmp" run "outside a git repo: push blocked" 2 "git push origin main" "BLOCKED"

rm -rf "$XDG_CACHE_HOME"
export STUB_LOGIN=caneff STUB_OWNER=caneff
run "owned repo: first worktree earns the verdict" 0 "git push origin main"
git -C "$repo" commit -q --allow-empty -m init
git -C "$repo" worktree add -q "$tmp/wt2" -b wt2
export STUB_LOGIN= STUB_OWNER=
RUN_CWD="$tmp/wt2" run "second worktree of an owned repo allowed with gh down" 0 "git push origin wt2"

git -C "$repo" worktree add -q "$tmp/wt3" -b wt3
git -C "$tmp/wt3" remote set-url origin git@github.com:CANEFF/agent-skills.git
RUN_CWD="$tmp/wt3" run "scp-style, mixed-case origin shares the cached verdict" 0 "git push origin wt3"
git -C "$tmp/wt3" remote set-url origin https://github.com/caneff-agent/skills.git
RUN_CWD="$tmp/wt3" run "look-alike repo name does not share the cached verdict" 2 "git push origin wt3" "could not verify"

# A push is judged by the repo it is sent to, with no fork->parent
# substitution, and a PR by its base repo (Chris, 2026-11-09). The fixture is
# such a fork: origin is the owned fork, upstream its parent, someone else's.
make_fork_fixtures
rm -rf "$XDG_CACHE_HOME"
RUN_CWD="$fork" run "owned fork: push to origin allowed" 0 "git push origin master"
RUN_CWD="$fork" run "owned fork: bare push goes to origin, allowed" 0 "git push"
RUN_CWD="$fork" run "owned fork: push to the named non-owned remote blocked" 2 \
  "git push upstream master" "swaroopg92/penpa-edit"
run "owned fork: -C push to the named non-owned remote blocked" 2 \
  "git -C $fork push -u upstream master" "swaroopg92/penpa-edit"
RUN_CWD="$fork" run "owned fork: push to a non-owned URL blocked" 2 \
  "git push https://github.com/swaroopg92/penpa-edit.git master" "BLOCKED"
RUN_CWD="$fork" run "owned fork: a later push in the chain to a non-owned remote blocked" 2 \
  "git push origin master && git push upstream master" "swaroopg92/penpa-edit"
RUN_CWD="$fork" run "owned fork: --repo naming the non-owned remote blocked" 2 \
  "git push --repo=upstream" "swaroopg92/penpa-edit"
RUN_FORBID="retry" RUN_CWD="$fork" run "push: a remote read from a shell variable is refused, not called a blip" 2 \
  'git push "$R" master' "cannot tell where to"
RUN_CWD="$fork" run "push: a backslash-newline before the remote still reads it" 2 \
  "git push \\
upstream master" "swaroopg92/penpa-edit"
RUN_CWD="$fork" run "push: a subshell around the push still reads the remote" 2 \
  "( git push upstream)" "swaroopg92/penpa-edit"
RUN_CWD="$fork" run "push: a word that is no remote, URL or path is refused" 2 \
  "git push nosuchremote master" "no remote configured"
RUN_CWD="$fork" run "push: a comment on the push line is refused" 2 \
  "git push origin master # note" "cannot tell where to"
RUN_CWD="$solo" run "push: a leading cd into a non-owned checkout is judged there, blocked as foreign" 2 \
  "cd $fork && git push upstream master" "swaroopg92/penpa-edit"
RUN_FORBID="cannot tell where to" RUN_CWD="$fork" run "push: a leading cd into an owned checkout is allowed" 0 \
  "cd $solo && git push origin main"
RUN_FORBID="cannot tell where to" RUN_CWD="$fork" run "push: a quoted leading cd path is allowed" 0 \
  "cd \"$solo\" && git push origin main"
RUN_FORBID="-C path" RUN_CWD="$solo" run "push: a leading cd to a path that is no checkout is refused, naming the cd path" 2 \
  "cd $tmp/nonexistent && git push origin main" "the leading cd path that does not resolve"
RUN_CWD="$solo" run "push: a relative leading cd is refused" 2 \
  "cd ../repo && git push origin main" "cannot tell where to"
RUN_CWD="$solo" run "push: a second literal cd is judged in its directory, allowed" 0 \
  "cd $solo && cd $fork && git push origin master"
RUN_CWD="$solo" run "push: a second literal cd is judged in its directory, blocked as foreign" 2 \
  "cd $solo && cd $fork && git push upstream master" "swaroopg92/penpa-edit"
RUN_CWD="$solo" run "push: a cd that is not leading is refused" 2 \
  "git status && cd $solo && git push origin main" "a cd or pushd"
RUN_CWD="$fork" run "push: a leading cd joined by ; is judged there, allowed" 0 \
  "cd $solo ; git push origin main"
RUN_CWD="$solo" run "push: a leading cd with a variable path is refused" 2 \
  'cd $D && git push origin main' "cannot tell where to"
RUN_CWD="$solo" run "push: a leading cd path holding a \$ after a slash is refused" 2 \
  'cd /$D && git push origin main' "cannot tell where to"
# bash's cd drops `link/..` as text; realpath follows the link first, so the
# two would name different checkouts: refused, not guessed at.
ln -s "$solo" "$tmp/link-to-solo"
RUN_CWD="$solo" run "push: a leading cd path with a .. is refused" 2 \
  "cd $tmp/link-to-solo/../fork && git push upstream master" "a '..' in the leading cd path"
RUN_CWD="$solo" run "push: -C relative to the leading cd is judged there, blocked as foreign" 2 \
  "cd $tmp && git -C fork push upstream master" "swaroopg92/penpa-edit"
RUN_FORBID="cannot tell where to" RUN_CWD="$fork" run "push: -C relative to the leading cd, owned, allowed" 0 \
  "cd $tmp && git -C solo push origin main"
mkdir -p "$HOME/src"
ln -s "$solo" "$HOME/src/solo"
ln -s "$fork" "$HOME/src/fork"
RUN_FORBID="cannot tell where to" RUN_CWD="$fork" run "push: a leading cd then add, commit, push is allowed (#1978)" 0 \
  "cd $solo && git add -A && git commit -m x && git push origin main"
RUN_FORBID="cannot tell where to" RUN_CWD="$fork" run "push: a leading cd then reads, fetch, push is allowed (#1978)" 0 \
  "cd $solo && cat .git/HEAD | tail -1 && git fetch origin && git push origin main"
RUN_CWD="$solo" run "push: a chain after a leading cd into a non-owned checkout is blocked as foreign (#1978)" 2 \
  "cd $fork && git status && git push upstream master" "swaroopg92/penpa-edit"
RUN_FORBID="cannot tell where to" RUN_CWD="$fork" run "push: a leading cd ~/path is allowed (#1978)" 0 \
  "cd ~/src/solo && git push origin main"
RUN_CWD="$solo" run "push: a quoted leading cd ~/path is refused (#1978)" 2 \
  "cd \"~/src/solo\" && git push origin main" "cannot tell where to"
RUN_CWD="$solo" run "push: a leading cd ~/path into a non-owned checkout is blocked as foreign (#1978)" 2 \
  "cd ~/src/fork && git push upstream master" "swaroopg92/penpa-edit"
RUN_FORBID="cannot tell where to" RUN_CWD="$fork" run "push: a leading cd ~/path, add, commit, push in one command is allowed (#1978)" 0 \
  "cd ~/src/solo && git add -A && git commit -m x && git push origin main"
HOME=relative/home RUN_CWD="$solo" run "push: a leading cd ~ with a relative HOME is refused (#1978)" 2 \
  "cd ~/src/solo && git push origin main" "no absolute \$HOME"
# HOME=/ makes `cd ~` the root, not "no leading cd": judged there, which is no checkout.
HOME=/ RUN_CWD="$solo" run "push: a bare leading cd ~ with HOME=/ is judged at / (#1978)" 2 \
  "cd ~ && git push origin main" "the leading cd path that does not resolve"
RUN_CWD="$solo" run "push: cd ~user is refused (#1978)" 2 \
  "cd ~root/x && git push origin main" "a cd or pushd in the command"
RUN_CWD="$solo" run "push: a cd inside a subshell after the leading cd is refused (#1978)" 2 \
  "cd $solo && (cd $fork && git push origin master)" "a cd or pushd"
RUN_CWD="$solo" run "push: a chain with pushd after the leading cd is refused (#1978)" 2 \
  "cd $solo && pushd $fork && git push origin master" "a cd or pushd"
RUN_CWD="$solo" run "push: a relative cd then a chain is refused (#1978)" 2 \
  "cd ../fork && git add -A && git commit -m x && git push origin master" "cannot tell where to"
RUN_CWD="$fork" run "push: -o's value is not read as the remote" 2 \
  "git push -o ci.skip upstream master" "swaroopg92/penpa-edit"
RUN_CWD="$fork" run "push: -o's value is skipped on an owned remote too" 0 \
  "git push -o ci.skip origin master"
RUN_CWD="$fork" run "push: git -c before the verb still judged" 2 \
  "git -c push.default=current push upstream master" "swaroopg92/penpa-edit"
RUN_CWD="$fork" run "push: git --no-pager before the verb still judged" 2 \
  "git --no-pager push upstream master" "swaroopg92/penpa-edit"
RUN_FORBID="SECRET" RUN_CWD="$fork" run "push: a token in a spelled-out URL never reaches the block text" 2 \
  "git push https://tok:SECRET@github.com/swaroopg92/penpa-edit.git master" "swaroopg92/penpa-edit"
git -C "$fork" config branch.master.pushRemote upstream
RUN_CWD="$fork" run "owned fork: bare push to a non-owned pushRemote blocked" 2 \
  "git push" "swaroopg92/penpa-edit"
RUN_CWD="$fork" run "owned fork: backgrounded bare push to a non-owned pushRemote blocked" 2 \
  "git push &" "swaroopg92/penpa-edit"
RUN_CWD="$fork" run "owned fork: named origin overrides a non-owned pushRemote" 0 "git push origin master"
git -C "$fork" config --unset branch.master.pushRemote
git -C "$fork" config remote.pushDefault upstream
RUN_CWD="$fork" run "owned fork: bare push to a non-owned pushDefault blocked" 2 "git push 2>&1" "swaroopg92/penpa-edit"
git -C "$fork" config --unset remote.pushDefault
git -C "$fork" config branch.master.remote upstream
RUN_CWD="$fork" run "owned fork: bare push to a non-owned branch remote blocked" 2 "git push" "swaroopg92/penpa-edit"
git -C "$fork" config --unset branch.master.remote
git -C "$fork" remote set-url --push origin https://github.com/swaroopg92/penpa-edit.git
RUN_CWD="$fork" run "owned fork: origin whose push URL is non-owned blocked" 2 \
  "git push origin master" "swaroopg92/penpa-edit"
git -C "$fork" remote set-url --delete --push origin https://github.com/swaroopg92/penpa-edit.git

foreign=https://github.com/someone-else/x
for handed in "sh -c \"git push $foreign main\"" "echo 'git push $foreign main' | bash" \
    "eval \"git push $foreign main\"" $'bash <<EOS\n'"git push $foreign main"$'\nEOS' \
    "sh -c '\"git\" push $foreign main'" "sh -c 'git \"push\" $foreign main'" \
    "sh -c '\\git push $foreign main'" "bash -c 'git push;ls'; git push $foreign"; do
  run "blocked: $handed" 2 "$handed" "you don't own"
done
RUN_CWD="$fork" run "an owned push handed to a shell allowed" 0 "sh -c \"git push origin master\""
for shell in "bash -s" "bash -x" "sh -s" "bash /dev/stdin" "bash 2>&1" "bash -o pipefail"; do
  run "blocked: a push in a heredoc fed to $shell" 2 "$shell <<EOS"$'\n'"git push $foreign main"$'\nEOS' "you don't own"
done
run "a heredoc nothing runs is still text" 0 $'cat > n.md <<\'EOF\'\n'"git push $foreign main"$'\nEOF'

finish
