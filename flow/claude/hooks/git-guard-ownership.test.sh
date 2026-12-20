#!/usr/bin/env bash
# The owner lookup and the merge policy (git-guard-ownership-lib.sh).
# Run: bash flow/claude/hooks/git-guard-ownership.test.sh
set -uo pipefail
# shellcheck source=git-guard-testlib.sh
. "$(dirname "${BASH_SOURCE[0]}")/git-guard-testlib.sh" || exit 1
export STUB_LOGIN=caneff STUB_OWNER=caneff
git -C "$repo" commit -q --allow-empty -m init

# Merging a PR follows ownership (#790): the controller merges on an owned
# repo, and every other repo's merge stays the user's.
rm -rf "$XDG_CACHE_HOME"
export STUB_LOGIN=caneff STUB_OWNER=caneff
run "gh pr merge allowed on owned repo" 0 "gh pr merge 12 --repo caneff/agent-skills --squash"
run "gh pr merge allowed on owned repo, no --repo" 0 "gh pr merge 12 --squash"
run "gh pr merge naming someone else's repo blocked from an owned checkout" 2 \
  "gh pr merge 12 --repo someone-else/agent-skills --squash" "BLOCKED"
run "gh pr merge -R naming someone else's repo blocked" 2 \
  "gh pr merge 12 -R someone-else/agent-skills" "BLOCKED"
run "pr_settle.py --merge allowed on owned repo" 0 \
  "python3 ~/.agents/skills/implement/pr_settle.py 12 --repo caneff/agent-skills --head abc --merge"
run "pr_settle.py --merge naming someone else's repo blocked" 2 \
  "python3 ~/.agents/skills/implement/pr_settle.py 12 --repo someone-else/agent-skills --head abc --merge" "BLOCKED"
run "pr_settle.py without --merge is a read, allowed on someone else's repo" 0 \
  "python3 ~/.agents/skills/implement/pr_settle.py 12 --repo someone-else/agent-skills"
run "gh pr merge on someone else's PR URL blocked" 2 \
  "gh pr merge https://github.com/someone-else/agent-skills/pull/12 --squash" "BLOCKED"
# A --repo that is a filesystem path names no repo owner (#803). The controller's
# merge (implement/references/merge.md § The merge) is followed by
# merge-cleanup --repo <path>.
run "owned merge chained with merge-cleanup --repo <path> allowed" 0 \
  "gh pr merge 1 --repo caneff/x --squash && merge-cleanup --repo /home/caneff/.agents/skills b"
run "owned merge chained with -R ./repo on another command allowed" 0 \
  "gh pr merge 1 --repo caneff/x && some-tool -R ./repo"
run "owned merge chained with --repo ~/src/x on another command allowed" 0 \
  "gh pr merge 1 --repo caneff/x && some-tool --repo ~/src/x"
run "owned merge chained with a four-segment relative --repo path allowed" 0 \
  "gh pr merge 1 --repo caneff/x && some-tool --repo src/someone-else/x/y"
run "owned merge chained with a two-segment absolute --repo path allowed" 0 \
  "gh pr merge 1 --repo caneff/x && some-tool --repo /srv/x"
run "gh pr merge naming an owned repo in host form allowed" 0 \
  "gh pr merge 1 --repo github.com/caneff/x"
run "gh pr merge naming someone else's repo in host form blocked" 2 \
  "gh pr merge 1 --repo github.com/someone-else/x" "BLOCKED"
# gh takes a URL as --repo too: its OWNER is the segment after the host (a
# user@ stays in the host), and a URL with no OWNER there fails closed.
run "gh pr merge naming an owned repo by https URL allowed" 0 \
  "gh pr merge 1 --repo https://github.com/caneff/agent-skills"
run "gh pr merge naming someone else's repo by https URL blocked" 2 \
  "gh pr merge 1 --repo https://github.com/someone-else/x" "BLOCKED"
run "GH_REPO naming someone else's repo by https URL blocked" 2 \
  "GH_REPO=https://github.com/someone-else/x gh pr merge 1" "BLOCKED"
# The scanner (command-scan-lib.sh) decides what text is a command. Each case
# below is a foreign merge the scanner must still see, or text it must not
# take for one.
run "foreign merge after a comment holding an apostrophe blocked" 2 \
  "# don't skip this
gh pr merge 1 --repo someone-else/x" "BLOCKED"
run "foreign merge after an escaped space before # blocked" 2 \
  'echo a\ #x; gh pr merge 5 --repo someone-else/x' "BLOCKED"
run "foreign merge after a here-string blocked" 2 \
  "cat <<<x
gh pr merge 5 --repo someone-else/x" "BLOCKED"
run "foreign merge after a shift in arithmetic blocked" 2 \
  'echo $((a << b))
gh pr merge 5 --repo someone-else/x' "BLOCKED"
run "foreign merge inside a heredoc body is text" 0 \
  "cat > notes.md <<'EOF'
gh pr merge 5 --repo someone-else/x
EOF"
run "gh pr merge naming someone else's repo by ssh URL blocked" 2 \
  "gh pr merge 1 --repo ssh://git@github.com/someone-else/x" "BLOCKED"
run "gh pr merge with a URL --repo naming no owner blocked" 2 \
  "gh pr merge 1 --repo https://github.com" "BLOCKED"
# scp-style `user@host:OWNER/REPO` (#805): no scheme, so OWNER sits after the
# colon in the first slash-segment, not the whole host:owner chunk.
run "gh pr merge naming an owned repo by scp-style --repo allowed" 0 \
  "gh pr merge 1 --repo git@github.com:caneff/x"
run "gh pr merge naming an owned repo by scp-style -R allowed" 0 \
  "gh pr merge 1 -R git@github.com:caneff/x"
run "GH_REPO naming an owned repo by scp-style value allowed" 0 \
  "GH_REPO=git@github.com:caneff/x gh pr merge 1"
run "gh pr merge naming someone else's repo by scp-style --repo blocked" 2 \
  "gh pr merge 1 --repo git@github.com:someone-else/x" "BLOCKED"
run "GH_REPO naming someone else's repo by scp-style value blocked" 2 \
  "GH_REPO=git@github.com:someone-else/x gh pr merge 1" "BLOCKED"
run "gh pr merge naming someone else's repo by scp-style -R blocked" 2 \
  "gh pr merge 1 -R git@github.com:someone-else/x" "BLOCKED"
run "gh pr merge with a scp-style --repo naming no owner blocked" 2 \
  "gh pr merge 1 --repo git@github.com:x" "BLOCKED"
run "owned merge chained with a one-segment -R value allowed" 0 \
  "gh pr merge 1 --repo caneff/x && grep -R pattern ."
run "someone else's repo on the merge still blocked beside a path --repo" 2 \
  "merge-cleanup --repo /home/caneff/.agents/skills b && gh pr merge 1 --repo someone-else/x" "BLOCKED"
# Another command's -R is not gh's repo flag (#2939).
for other in "ls -R some/dir" "rg -R foo/bar x" "/bin/ls -R some/dir" "grep -R pattern some/dir" \
    "sudo chown -R me:me some/dir" "ls \"-R\" some/dir" "ls -Rsome/dir"; do
  run "merge after '$other' allowed" 0 "$other && gh pr merge 12"
  run "create after '$other' allowed" 0 "$other && gh pr create --fill"
done
run "create after ls -R of a variable path allowed" 0 "ls -R \"\$d\" && gh pr create --fill"
# The words are read, so a quoted separator starts no command.
run "a quoted ';ls' does not hide gh's own -R" 2 \
  "gh pr merge 12 --subject 'x; ls' -R someone-else/x" "BLOCKED"
run "a quoted '; ls' does not hide a -R on the next line's gh" 2 \
  "echo ';' ls && gh pr merge 12 -R someone-else/x" "BLOCKED"
run "a command this list does not name keeps its -R" 2 \
  "sometool -R someone-else/x && gh pr merge 12" "BLOCKED"
run "a -R after ls handed to a shell is still read" 2 \
  "sh -c 'gh pr merge 12'; ls -R someone-else/x" "you don't own"
run "a \$'...' word keeps every -R" 2 \
  "ls -R someone-else/x \$'a' && gh pr merge 12" "BLOCKED"
run_without_reader "a -R stays read when the reader cannot run" 2 \
  "ls -R some/dir && gh pr merge 12" "BLOCKED"
# gh takes the repo flag before `pr` and between `pr` and the verb (#2939).
for spelled in "gh pr -R someone-else/x merge 1" "gh pr --repo=someone-else/x merge 1" \
    "gh pr -Rsomeone-else/x merge 1" "gh pr -R 'someone-else/x' merge 1" \
    "gh -R someone-else/x pr merge 1" "gh --repo someone-else/x pr merge 1" \
    "gh -R someone-else/x pr create --fill" "gh pr -Rsomeone-else/x create --fill"; do
  run "blocked: $spelled" 2 "$spelled" "you don't own"
done
run "owned repo flag between pr and merge allowed" 0 "gh pr -R caneff/agent-skills merge 1"
run "gh pr view with a flag is no merge" 0 "gh pr -R someone-else/x view 1"

# Same rationale as the repo_is_owned case above (#810), for a named owner.
run "gh pr merge naming an owned repo in a different case allowed" 0 \
  "gh pr merge 1 --repo CANEFF/agent-skills"
run "gh pr merge naming someone else's repo in a different case blocked" 2 \
  "gh pr merge 1 --repo Someone-Else/agent-skills" "BLOCKED"

rm -rf "$XDG_CACHE_HOME"
export STUB_LOGIN=caneff STUB_OWNER=someone-else
run "gh pr merge blocked on unowned repo" 2 "gh pr merge 12 --squash" "gh pr merge"
run "gh pr merge later in a chain blocked on unowned repo" 2 \
  "git status && gh pr merge 12 --squash" "gh pr merge"
run "gh pr merge run by bash -c blocked on unowned repo" 2 \
  "bash -c 'gh pr merge 12 --squash'" "gh pr merge"
run "gh pr merge in a command substitution blocked on unowned repo" 2 \
  "echo \"\$(gh pr merge 12 --squash)\"" "gh pr merge"
# Only the command is guarded, not the phrase: reading or searching for it runs
# nothing (a read-only grep was blocked before #790).
run "grep for the phrase allowed on unowned repo" 0 "grep 'gh pr merge' flow/claude/CLAUDE.md"
run "phrase mid-sentence in a commit message allowed on unowned repo" 0 \
  "git commit -m \"docs: the controller runs gh pr merge after CLEAN\""
run "rg for the phrase in a substitution allowed on unowned repo" 0 \
  "n=\$(rg -c \"gh pr merge\" implement/SKILL.md)"

run "gh pr merge chained with no spaces blocked on unowned repo" 2 \
  "git status&&gh pr merge 12 --squash" "gh pr merge"
# A --repo naming an owned repo, on another command or in a quoted subject,
# never stands in for this checkout's ownership.
run "owned --repo on another command does not unlock an unowned checkout" 2 \
  "gh pr view 5 --repo caneff/agent-skills && gh pr merge 12" "gh pr merge"
run "an apostrophe in double quotes does not hide a later merge" 2 \
  "git commit -m \"don't\" && gh pr merge 12 && echo 'ok'" "gh pr merge"
run "gh pr merge in a heredoc fed to bash blocked on unowned repo" 2 \
  $'bash <<EOF\ngh pr merge 12 --squash\nEOF' "gh pr merge"
run "phrase search with a --type sh flag allowed on unowned repo" 0 \
  "rg \"gh pr merge 12\" --type sh"
run "a bash run chained with a phrase grep allowed on unowned repo" 0 \
  "bash tests/all.sh && grep -rn \"gh pr merge --squash\" ."
run "backticks inside single quotes allowed on unowned repo" 0 \
  "gh issue comment 5 --body 'run \`gh pr merge 12\` after CLEAN'"
run "gh pr merge piped into a shell blocked on unowned repo" 2 \
  "echo 'gh pr merge 12' | sh" "gh pr merge"

rm -rf "$XDG_CACHE_HOME"
export STUB_LOGIN=caneff STUB_OWNER=caneff
run "GH_REPO naming someone else's repo blocked from an owned checkout" 2 \
  "GH_REPO=someone-else/agent-skills gh pr merge 12" "BLOCKED"
# Owned verdict now cached; a named owner still needs the login to compare.
export STUB_LOGIN= STUB_OWNER=
run "named owner blocked when the login lookup fails" 2 \
  "gh pr merge 12 --repo caneff/agent-skills" "BLOCKED"

rm -rf "$XDG_CACHE_HOME"
export STUB_LOGIN= STUB_OWNER=
run "gh pr merge blocked when ownership lookup fails" 2 "gh pr merge 12 --squash" "BLOCKED"
export STUB_LOGIN=caneff STUB_OWNER=caneff

# The merge block tells a gh failure from a foreign repo, as the push block
# does (#1309).
rm -rf "$XDG_CACHE_HOME"
export STUB_LOGIN= STUB_OWNER= STUB_ERR="boom: network unreachable"
RUN_FORBID="you don't own" run "merge with gh failing names the verify failure, with gh's error" 2 \
  "gh pr merge 12 --squash" "(gh: boom: network unreachable)"
unset STUB_ERR
export STUB_LOGIN=caneff STUB_OWNER=someone-else
rm -rf "$XDG_CACHE_HOME"
RUN_FORBID="could not verify" run "merge on a foreign origin prints the not-owned line, no hedge" 2 \
  "gh pr merge 12 --squash" "merges a PR on a repo you don't own."

# gh answering that the repo does not exist for this login is an answer,
# not a blip to retry: the repo is not this login's (#1309).
rm -rf "$XDG_CACHE_HOME"
export STUB_LOGIN=caneff STUB_OWNER= \
  STUB_ERR="GraphQL: Could not resolve to a Repository with the name 'caneff/agent-skills'. (repository)"
RUN_FORBID="could not verify" run "repo gh cannot see is not owned, not a lookup failure" 2 \
  "git push origin main" "pushing to a repo you don't own."
run "repo gh cannot see: the block carries gh's answer and the token hint" 2 \
  "git push origin main" "the gh token cannot see it"
unset STUB_ERR
export STUB_LOGIN=caneff STUB_OWNER=caneff

# A merge outside any checkout is unverifiable, not foreign (#1309).
rm -rf "$XDG_CACHE_HOME"
RUN_CWD="$tmp" RUN_FORBID="you don't own" run "merge outside a checkout is a lookup failure" 2 \
  "gh pr merge 12 --repo caneff/agent-skills" "could not verify ownership of this checkout (not inside a git checkout)"

# The merge's own login read keeps gh's error text (#1309).
rm -rf "$XDG_CACHE_HOME"
# Prime the ownership cache with an owned verdict on this checkout's PR base;
# no assertion of its own, the cases below read it. A merge earns it: a push
# earns a verdict on the remote it sends to, which never vouches for a base.
printf '%s' "gh pr merge 12 --squash" | jq -Rs '{tool_name:"Bash",tool_input:{command:.}}' \
  | (cd "$repo" && PATH="$stubdir:$PATH" bash "$hook") >/dev/null 2>&1
export STUB_LOGIN= STUB_ERR="boom2: login read failed"
RUN_FORBID="you don't own" run "merge naming a repo, login read failing, keeps gh's text" 2 \
  "gh pr merge 1 --repo caneff/x" "(gh: boom2: login read failed)"
RUN_FORBID="ownership of caneff-agent/skills" run "merge naming a repo, login read failing, names that repo's owner" 2 \
  "gh pr merge 1 --repo caneff/x" "could not verify ownership of the repo the command names (owner caneff)"
unset STUB_ERR
export STUB_LOGIN=caneff STUB_OWNER=caneff

# The owned-owners list (common/owned-owners.txt, #2005): an owner on it is
# owned though it is not the login, compared case-insensitively; an owner on
# neither is not. Pushes, PR bases and named repos all read the same list.
rm -rf "$XDG_CACHE_HOME"
export STUB_LOGIN=caneff STUB_OWNER=ChinStrap45
run "listed org's repo: push to default branch allowed" 0 "git push origin main"
rm -rf "$XDG_CACHE_HOME"
run "listed org's repo: gh pr merge allowed" 0 "gh pr merge 12 --squash"
export STUB_OWNER=caneff
run "gh pr merge naming a listed org's repo allowed" 0 "gh pr merge 12 --repo chinstrap45/sudokupad-scripts --squash"
run "gh pr merge naming an unlisted org blocked" 2 "gh pr merge 12 --repo chinstrap46/sudokupad-scripts --squash" "BLOCKED"
rm -rf "$XDG_CACHE_HOME"
export STUB_OWNER=chinstrap46
run "unlisted org's repo: push blocked" 2 "git push origin main" "gh pr create"
# A list the guard cannot read fails closed, said as a lookup failure, for
# every owner, the login's own included (#2005).
mkdir -p "$tmp/nolist/flow/claude/hooks"
copy_hooks "$tmp/nolist/flow/claude/hooks"
copy_run() { # <tree> <owner> <command>
  rm -rf "$XDG_CACHE_HOME"
  printf '%s' "$3" | jq -Rs '{tool_name:"Bash",tool_input:{command:.}}' \
    | (cd "$repo" && STUB_LOGIN=caneff STUB_OWNER=$2 PATH="$stubdir:$PATH" \
         bash "$1/flow/claude/hooks/block-dangerous-git.sh") 2>&1
}
for owner in chinstrap45 caneff; do
  out=$(copy_run "$tmp/nolist" "$owner" "git push origin main"); rc=$?
  if [ "$rc" = 2 ] && [[ "$out" == *"could not verify ownership"* && "$out" == *"owned-owners"* ]]; then
    echo "PASS: unreadable owned-owners list blocks $owner's push"
  else
    echo "FAIL: unreadable list, $owner — want exit 2 naming the list, got $rc: $out"; fails=1
  fi
done
# The hook reads a line as common/owners_test.py holds common/owners.py to:
# a comment, padding and a CRLF's CR are no part of the owner.
mkdir -p "$tmp/padded/flow/claude/hooks" "$tmp/padded/common"
copy_hooks "$tmp/padded/flow/claude/hooks"
printf '# owners\r\n\r\n  Org-A  # an org\r\n\tOrg-B\r\n' > "$tmp/padded/common/owned-owners.txt"
for owner in org-a ORG-B; do
  out=$(copy_run "$tmp/padded" "$owner" "git push origin main"); rc=$?
  if [ "$rc" = 0 ]; then echo "PASS: padded CRLF list entry $owner is owned"
  else echo "FAIL: padded CRLF list entry $owner — want exit 0, got $rc: $out"; fails=1; fi
done
out=$(copy_run "$tmp/padded" "org-c" "git push origin main"); rc=$?
if [ "$rc" = 2 ]; then echo "PASS: an owner off the padded list is not owned"
else echo "FAIL: org-c off the list — want exit 2, got $rc: $out"; fails=1; fi
rm -rf "$XDG_CACHE_HOME"
export STUB_LOGIN=caneff STUB_OWNER=caneff

# A merge is judged where gh runs, and never read as owned for want of a
# remote (#2855).
make_fork_fixtures
mkdir -p "$tmp/plain"
upstream_only="$tmp/upstream-only"
git init -q -b main "$upstream_only"
git -C "$upstream_only" remote add upstream https://github.com/swaroopg92/penpa-edit.git
own_upstream_only="$tmp/own-upstream-only"
git init -q -b main "$own_upstream_only"
git -C "$own_upstream_only" remote add upstream https://github.com/caneff/solo.git
bare="$tmp/no-remote"
git init -q -b main "$bare"
RUN_CWD="$solo" run "merge after a cd out of any checkout refused" 2 "cd $tmp/plain && gh pr merge 12" "cannot tell"
run "merge after a cd to a foreign fork refused from an owned session dir" 2 \
  "cd $fork && gh pr merge 12" "BLOCKED"
RUN_CWD="$upstream_only" run "merge with only a foreign upstream and no origin refused" 2 \
  "gh pr merge 12" "BLOCKED"
RUN_CWD="$own_upstream_only" run "merge with no origin and no resolved base refused" 2 \
  "gh pr merge 12" "no origin remote"
RUN_CWD="$bare" run "merge with no remote at all refused" 2 "gh pr merge 12" "no origin remote"
RUN_CWD="$fork" run "merge after a cd to an owned repo allowed from a fork" 0 \
  "cd $solo && gh pr merge 12"
RUN_CWD="$solo" run "merge after two cds refused" 2 "cd $solo && cd $fork && gh pr merge 12" "cannot tell"
RUN_CWD="$bare" run "merge naming its repo keeps its handling with no origin" 0 \
  "gh pr merge 12 --repo caneff/solo"
git -C "$fork" config remote.origin.gh-resolved base
RUN_CWD="$solo" run "merge after a cd to a standalone fork allowed" 0 "cd $fork && gh pr merge 12"
git -C "$fork" config --unset remote.origin.gh-resolved

# Every spelling of the repo flag gh takes is read (#2856).
rm -rf "$XDG_CACHE_HOME"
for flag in "-Rsomeone-else/repo" "-R=someone-else/repo" "--repo  someone-else/repo" \
    "-R   someone-else/repo" $'--repo \\\n someone-else/repo'; do
  RUN_CWD="$solo" run "merge naming someone else's repo as '$flag' blocked" 2 \
    "gh pr merge 12 $flag" "BLOCKED"
done
RUN_CWD="$solo" run "create naming someone else's repo with an attached -R blocked" 2 \
  "gh pr create -Rsomeone-else/repo" "BLOCKED"
RUN_CWD="$solo" run "ls -R beside an owned merge allowed" 0 "ls -R && gh pr merge 12"
RUN_CWD="$solo" run "a flag only ending in -R names no repo" 0 "gh pr merge 12 && tool --x-Ra/b"

finish
