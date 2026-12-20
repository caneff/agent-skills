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

# Class check (#2952): HOOK_VERBS against git itself. Every verb is run against
# a hooks directory whose hooks log; a `core.hooksPath` override must be refused
# for exactly the verbs that ran one (HOOK_VERBS says which hooks don't count).
# Auto maintenance is due only in the gc and maintenance probes: elsewhere
# pre-auto-gc depends on the repo's state, not on the verb.
verbs="$tmp/verb-check"
(
  export GIT_CONFIG_GLOBAL="$verbs/gitconfig" GIT_EDITOR=true GIT_SEQUENCE_EDITOR=true GIT_PAGER=cat
  mkdir -p "$verbs/hooks" "$verbs/base"
  printf '[user]\n\tname = test\n\temail = test@example.invalid\n[core]\n\thooksPath = %s\n[protocol "file"]\n\tallow = always\n' "$verbs/hooks" > "$GIT_CONFIG_GLOBAL"
  # The hook names of githooks(5) but reference-transaction, post-index-change
  # and fsmonitor-watchman (core.fsmonitor names that one, not core.hooksPath).
  for h in applypatch-msg pre-applypatch post-applypatch pre-commit pre-merge-commit prepare-commit-msg \
      commit-msg post-commit pre-rebase post-checkout post-merge pre-push pre-receive update proc-receive \
      post-receive post-update push-to-checkout pre-auto-gc post-rewrite sendemail-validate \
      p4-changelist p4-prepare-changelist p4-post-changelist p4-pre-submit; do
    printf '#!/bin/sh\necho %s >> "%s/log"\n' "$h" "$verbs" > "$verbs/hooks/$h"
    chmod +x "$verbs/hooks/$h"
  done

  set -e
  cd "$verbs/base"
  git init -q -b main sub
  echo s > sub/s; git -C sub add s; git -C sub commit -qm s
  git init -q --bare -b main bare.git
  # The remote's hooks are its own: an override on the client never reaches them.
  git -C bare.git config core.hooksPath "$verbs/none"
  git init -q -b main r
  cd r
  echo a > f; git add f; git commit -qm one
  git branch topic
  git submodule --quiet add "$verbs/base/sub" sm; git commit -qm sm
  echo b > g; git add g; git commit -qm two
  git checkout -q topic 2> /dev/null; echo t > t; git add t; git commit -qm topic; git checkout -q main
  git remote add origin ../bare.git
  git push -q origin main topic
  git format-patch -q -1 topic -o ..
  git clone -q ../bare.git ../ahead
  git -C ../ahead commit -q --allow-empty -m ahead; git -C ../ahead push -q origin main
  set +e

  # probe <setup> <git args...>: the args run in a fresh copy of the fixture,
  # after <setup>, with $verbs/in (when <setup> wrote it) as stdin. One line of
  # $verbs/probes: exit status, hooks that ran, the args.
  probe() {
    local setup=$1 rc; shift
    rm -rf "$verbs/w" "$verbs/in"; cp -r "$verbs/base" "$verbs/w"; cd "$verbs/w/r" || exit 1
    git update-index -q --refresh # the copy's files are new to the index
    if ! eval "$setup" > "$verbs/out" 2>&1; then rc=setup; else
      rm -f "$verbs/log"; [ -f "$verbs/in" ] || : > "$verbs/in"
      timeout 30 git "$@" < "$verbs/in" > "$verbs/out" 2>&1; rc=$?
    fi
    [ "$rc" = 0 ] || { echo "probe 'git $*' said:"; tail -n 3 "$verbs/out"; }
    printf '%s\t%s' "$rc" "$(sort -u "$verbs/log" 2>/dev/null | tr '\n' ' ')" >> "$verbs/probes"
    printf '\t%s' "$@" >> "$verbs/probes"; echo >> "$verbs/probes"
    cd "$verbs" || exit 1
  }
  dirty='echo x >> f; echo u > u'
  gc_due='git repack -q && git commit -q --allow-empty -m p && echo p > p && git add p && git commit -qm p && git repack -q && git config gc.autoPackLimit 1 && git config gc.autoDetach false'

  probe '' commit -q --allow-empty -m x
  probe '' push -q origin topic:t2
  probe '' send-pack ../bare.git topic:t3
  # A push as its client would send it: one new ref at a commit already there.
  probe 'git clone -q --bare . ../recv.git && l="0000000000000000000000000000000000000000 $(git rev-parse HEAD) refs/heads/rp"
    { printf "%04x%s\0 report-status" $((${#l} + 19)) "$l"; printf 0000; git pack-objects -q --stdout < /dev/null; } > "$verbs/in"' \
    receive-pack ../recv.git
  probe '' merge -q topic -m m
  probe '' pull -q --no-rebase --no-edit origin main
  probe '' rebase -q topic
  probe '' am -q ../0001-topic.patch
  probe '' cherry-pick topic
  probe '' revert --no-edit HEAD
  probe '' checkout -q topic
  probe '' checkout -- f
  probe '' switch -q topic
  probe "$dirty" restore f
  probe '' bisect start HEAD HEAD~2
  probe '' clone -q . ../c2
  probe 'git submodule deinit -q -f sm' submodule update --init
  probe '' submodule status
  probe '' worktree add -q ../wt topic
  probe '' worktree list
  probe 'git worktree add -q ../wt topic' worktree remove ../wt
  probe "$gc_due" gc --auto
  probe "$gc_due" maintenance run --auto --task=gc
  probe '' maintenance run
  probe '' hook run pre-commit
  probe "$dirty" stash
  probe "$dirty" stash -k
  probe "$dirty" stash push -u
  probe "$dirty" stash push --keep-index
  probe "$dirty" stash push -- f
  probe "$dirty" stash create
  probe "$dirty; git add u" stash push --staged
  probe "$dirty; git stash -q -u" stash pop
  probe "$dirty; git stash -q -u" stash apply
  probe "$dirty; git stash -q" stash branch sb
  probe "$dirty; git stash -q" stash drop
  probe "$dirty; git stash -q" stash list
  probe '' subtree add -q --prefix=st -m s "$verbs/base/sub" main
  probe 'git subtree add -q --prefix=st -m s "$verbs/base/sub" main && git -C ../sub commit -q --allow-empty -m q' \
    subtree pull -q --prefix=st -m p ../sub main
  probe 'git subtree add -q --prefix=st -m s "$verbs/base/sub" main' subtree split -q --prefix=st
  probe "$dirty" add .
  probe "$dirty" stage f
  probe '' apply --index ../0001-topic.patch
  probe '' branch nb
  probe '' bundle create ../b.bundle HEAD
  probe "$dirty" checkout-index -f -a
  probe 'echo u > u' clean -n
  probe '' commit-tree -m x 'HEAD^{tree}'
  probe '' config core.abbrev 12
  probe '' fast-import --quiet
  probe '' fetch -q origin
  probe 'git config --add probe.repo "$PWD"' for-each-repo --config=probe.repo commit -q --allow-empty -m x
  probe '' fetch-pack -q ../bare.git refs/heads/main
  probe '' filter-branch -f --msg-filter cat HEAD~1..HEAD
  probe '' hash-object -w f
  probe 'git pack-objects -q --all --stdout < /dev/null > ../p.pack' index-pack ../p.pack
  probe '' init -q ../i2
  probe '' init-db -q ../i3
  probe "$dirty" merge-index -o git-merge-one-file -a
  probe 'git branch t2 "$(git commit-tree -m t2 -p HEAD~2 "topic^{tree}")"' merge-octopus HEAD~2 -- HEAD topic t2
  probe '' merge-ours HEAD~1 -- HEAD topic
  probe '' merge-recursive HEAD~2 -- HEAD topic
  probe '' merge-resolve HEAD~2 -- HEAD topic
  probe '' merge-subtree HEAD~2 -- HEAD topic
  probe 'printf "object %s\ntype commit\ntag t\ntagger t <t@example.invalid> 0 +0000\n\nm\n" "$(git rev-parse HEAD)" > "$verbs/in"' mktag
  probe '' mktree
  probe '' mv g h
  probe '' notes add -m n
  probe '' pack-refs --all
  probe '' prune
  probe 'mkdir ../q && git format-patch -1 topic --stdout > ../q/q.patch && echo q.patch > ../q/series' \
    quiltimport --patches ../q
  probe '' read-tree -m -u HEAD
  probe '' reflog expire --all
  probe '' remote update
  probe '' repack -q -a -d
  probe '' replace HEAD topic
  probe '' rerere
  probe '' reset -q HEAD~1
  probe '' reset -q --keep HEAD~1
  probe '' rm -q g
  probe '' sparse-checkout set nothing
  probe '' symbolic-ref HEAD refs/heads/topic
  probe '' tag -a -m t v1
  probe 'git pack-objects -q --all --stdout < /dev/null > "$verbs/in"' unpack-objects -q
  probe '' update-index --refresh
  probe '' update-ref refs/heads/zz HEAD
  probe '' write-tree
) || { echo "FAIL: class: the probes did not run to the end"; fails=1; }

python3 - "$here" "$verbs/probes" "$(git --list-cmds=builtins,main)" <<'PY' || fails=1
import shlex
import sys

here, probes, listed = sys.argv[1:]
sys.path.insert(0, here)
from footgun_hook_bypass import HOOK_VERBS, hook_bypass

# The guard lists these on githooks(5)'s word: they need a mail or Perforce
# server.
unprobed = {"send-email", "p4"}
# Reads, transport helpers, daemons and editors: nothing a hook guards.
no_hook = set("""
annotate archive blame bugreport cat-file check-attr check-ignore check-mailmap
check-ref-format checkout--worker cherry column commit-graph count-objects
credential credential-cache credential-cache--daemon credential-store daemon
describe diagnose diff diff-files diff-index diff-tree difftool difftool--helper
fast-export fmt-merge-msg for-each-ref format-patch fsck fsck-objects
fsmonitor--daemon get-tar-commit-id grep help http-backend http-fetch http-push
imap-send instaweb interpret-trailers log ls-files ls-remote ls-tree mailinfo
mailsplit merge-base merge-file merge-tree mergetool merge-recursive-ours
merge-recursive-theirs merge-one-file multi-pack-index name-rev pack-objects
pack-redundant patch-id pickaxe prune-packed range-diff remote-ext remote-fd
remote-ftp remote-ftps remote-http remote-https request-pull rev-list rev-parse
sh-i18n--envsubst shell shortlog show show-branch show-index show-ref status
stripspace submodule--helper unpack-file update-server-info upload-archive
upload-archive--writer upload-pack var verify-commit verify-pack verify-tag
version web--browse whatchanged
""".split())
# GUIs and bridges to other version control, which may run hooks: not installed
# where this was written, so never measured.
unmeasured = set("citool gui gitk svn cvsserver cvsimport cvsexportcommit archimport".split())
bad, fired, refused = [], set(), {}
probed = set()
for line in open(probes):
    rc, hooks, *args = line.rstrip("\n").split("\t")
    hooks = hooks.split()
    verb, text = args[0], "git " + shlex.join(args)
    refusal = hook_bypass("git -c core.hooksPath=/dev/null " + shlex.join(args))
    probed.add(verb)
    # A probe that did not run says nothing about its hooks.
    if rc != "0":
        bad.append(f"probe failed ({rc}): {text}")
    if hooks:
        fired.add(verb)
        if not refusal:
            bad.append(f"allowed, but ran {' '.join(sorted(hooks))}: {text}")
    elif refusal:
        refused[verb] = text
for verb, text in refused.items():
    if verb not in fired:
        bad.append(f"refused, but no probe of {verb} ran a hook: {text}")
for verb in sorted(set(HOOK_VERBS) - unprobed - fired):
    bad.append(f"in HOOK_VERBS, but no probe ran a hook: {verb}")
# An empty listing would leave nothing to be missing.
if "commit" not in listed.split():
    bad.append("git --list-cmds did not name its verbs")
for verb in sorted(set(listed.split()) - probed - unprobed - no_hook - unmeasured):
    bad.append(f"git has a verb with no probe: {verb}")
for message in bad:
    print(f"FAIL: class: {message}")
if not bad:
    print(f"PASS: class: HOOK_VERBS matches git over {len(probed)} verbs")
sys.exit(1 if bad else 0)
PY

# A tokenizer that cannot run is not an answer of "no bypass".
printf '#!/bin/sh\nexit 1\n' > "$tmp/bin/python3"; chmod +x "$tmp/bin/python3"
run "bypass: a broken python3 blocks" 2 "git log -n 3" "could not scan"
rm "$tmp/bin/python3"

finish
