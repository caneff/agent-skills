#!/usr/bin/env bash
# A push, a forced worktree removal and a `gh pr create` judged where each one
# runs, with a literal `NAME=...` resolved in `-C` and `--repo` (#3091,
# git-guard-walk-lib.sh, git_guard_walk.py). The allowed shapes are the ones in
# docs/research/2026-12-20-hook-friction-review.md § R1, § R2 and § R4; the
# refused ones are what the rulings keep refused.
# Run: bash flow/claude/hooks/git-guard-walk.test.sh
set -uo pipefail
# shellcheck source=git-guard-testlib.sh
. "$(dirname "${BASH_SOURCE[0]}")/git-guard-testlib.sh" || exit 1
export STUB_LOGIN=caneff STUB_OWNER=caneff

make_fork_fixtures
echo "caneff/agent-skills caneff false -" >> "$tmp/repos"
git -C "$repo" commit -q --allow-empty -m init
printf '[ -d x ]\n' > "$tmp/script.sh"
ln -s "$repo" "$HOME/r"

# --- R1: the cds before a push, read in order. ---
RUN_CWD="$tmp" run "a leading cd; allowed" 0 "cd $repo; git push origin main"
RUN_CWD="$tmp" run "a leading cd and a newline allowed" 0 "cd $repo"$'\n'"git push origin main"
RUN_CWD="$tmp" run "a leading cd && allowed (unchanged)" 0 "cd $repo && git push origin main"
RUN_CWD="$tmp" run "a cd after other commands allowed" 0 \
  "tail $tmp/script.sh; cd $repo && git add -A && git commit -qm x && git push origin main"
RUN_CWD="$tmp" run "a leading cd and a later cd allowed" 0 \
  "cd $solo && git push origin main; cd $repo && git push origin main"
RUN_CWD="$tmp" run "a ~ cd allowed" 0 "cd ~/r; git push origin main"
RUN_CWD="$tmp" run "a push after a substitution on its own line allowed" 0 \
  "cd $repo; SHA=\$(git rev-parse HEAD); git push origin main"
RUN_CWD="$tmp" run "a heredoc nothing runs between the cd and the push allowed" 0 \
  "cd $repo; cat > $tmp/body.md <<'E'"$'\nbody\nE\n'"git push origin main"
RUN_CWD="$tmp" run "a push piped to tail, then more commands, allowed" 0 \
  "cd $repo; git push -q origin main 2>&1 | tail -5; git status --porcelain"
RUN_CWD="$tmp" run "a push in a loop after the cd allowed" 0 \
  "cd $repo; for b in main; do git push origin \$b; done"

# Each push is judged in the directory current at its position.
RUN_CWD="$tmp" run "a foreign push after an owned cd blocked" 2 \
  "cd $repo; git push origin main; cd $fork; git push upstream master" "swaroopg92/penpa-edit"
RUN_CWD="$repo" run "a push before the cd runs in the session checkout, and a later foreign one is blocked" 2 \
  "git push origin main; cd $fork; git push upstream master" "swaroopg92/penpa-edit"
RUN_CWD="$fork" run "a foreign push before the cd that would make it owned is blocked" 2 \
  "git push upstream master; cd $repo; git push origin main" "swaroopg92/penpa-edit"

# What stays refused.
for shape in \
  "(cd $repo && git push origin main)" \
  "if true; then cd $repo; git push origin main; fi" \
  "for d in a; do cd $repo; git push origin main; done" \
  "f() { cd $repo; }; f; git push origin main" \
  "true || cd $repo; git push origin main" \
  "false && cd $repo; git push origin main" \
  "cd $repo || exit 1; git push origin main" \
  "cd $repo | cat; git push origin main" \
  "cd $repo & git push origin main" \
  "pushd $repo; git push origin main" \
  "cd $repo/../repo; git push origin main" \
  "cd \$HOME; git push origin main" \
  "cd \$(dirname $repo/x); git push origin main" \
  "cd $tmp/nosuch; git push origin main" \
  "cd repo; git push origin main" \
  "bash -c 'cd $repo; git push origin main'" \
  "echo \$(cd $repo; git push origin main)" \
  "cd '~/r'; git push origin main" \
  "cd $solo; GIT_DIR=$fork/.git git push upstream master" \
  "cd $solo; git --git-dir=$fork/.git push upstream master"; do
  RUN_CWD="$tmp" run "refused: $shape" 2 "$shape" "cannot tell where to"
done

RUN_CWD="$tmp" run "GIT_DIR exported before the cds: the old reading refuses, the walk does not judge it" 2 \
  "export GIT_DIR=$fork/.git; cd $solo; git push upstream master" "a cd or pushd"

# A wrapper the walk does not unwrap still holds a push or a create: it is judged
# in the directory current at its position, never skipped.
for wrapper in setsid "flock /tmp/x.lock" "sudo -E" "time -p" taskset doas; do
  RUN_CWD="$tmp" run "a push behind '$wrapper' after a ; cd is judged, blocked as foreign" 2 \
    "cd $fork; $wrapper git push upstream master" "swaroopg92/penpa-edit"
done
RUN_CWD="$tmp" run "a push behind setsid with -C \$W is judged, blocked as foreign" 2 \
  "W=$fork; setsid git -C \$W push upstream master" "swaroopg92/penpa-edit"
RUN_CWD="$tmp" run "a create behind setsid after a ; cd is judged, blocked as foreign" 2 \
  "cd $fork; setsid gh pr create --title t" "swaroopg92/penpa-edit"
RUN_CWD="$tmp" run "a push behind setsid in a subshell cd stays refused" 2 \
  "(cd $fork && setsid git push upstream master)" "cannot tell where to"
RUN_CWD="$tmp" run "a function that rewrites the variable clears what was known of it" 2 \
  "f() { W=$fork; }; W=$solo; f; git -C \$W push origin master" "cannot tell where to"

# Text handed to a shell is read whole by the old reading, never by the walk.
RUN_CWD="$tmp" run "a push in a heredoc fed to bash, after a ; cd, refused" 2 \
  "cd $solo; bash <<EOS"$'\n'"git push upstream master"$'\nEOS' "BLOCKED"
RUN_CWD="$tmp" run "a push in a \$'...' word, after a ; cd, refused" 2 \
  "cd $solo; git push \$'upstream' master" "BLOCKED"

# --- R1: gh pr create in the directory current at its position. ---
RUN_CWD="$tmp" run "gh pr create after a ; cd allowed" 0 "cd $repo; gh pr create --title t"
RUN_CWD="$tmp" run "gh pr create after a later cd to a fork blocked" 2 \
  "cd $solo; gh pr create --title t; cd $fork; gh pr create --title t" "swaroopg92/penpa-edit"
RUN_CWD="$tmp" run "gh pr create behind a subshell cd refused" 2 \
  "(cd $repo && gh pr create --title t)" "cannot tell its base"

# --- R1, R4: a forced worktree removal. ---
for n in 1 2 3 4 5 6; do
  git -C "$repo" worktree add -q --detach "$repo/.scratch/rm-$n"
done
mkdir -p "$repo/.claude/worktrees"
git -C "$repo" worktree add -q --detach "$repo/.claude/worktrees/dirty"
printf 'two\n' > "$repo/.claude/worktrees/dirty/new"
RUN_CWD="$tmp" run "a ; cd, then a relative scratch removal, allowed" 0 \
  "cd $repo; git worktree remove --force .scratch/rm-1"
RUN_CWD="$tmp" run "a removal after other commands and a later cd allowed" 0 \
  "echo a; cd $solo; echo b; cd $repo; git worktree remove --force .scratch/rm-2"
RUN_CWD="$tmp" run "a dirty worktree after a ; cd still refused" 2 \
  "cd $repo; git worktree remove --force .claude/worktrees/dirty" "would lose"
RUN_CWD="$tmp" run "a removal behind a cd in a subshell refused" 2 \
  "(cd $repo && git worktree remove --force .scratch/rm-3)" "cannot tell that nothing would be lost"

run "R4: a python -c in another pipeline does not hand the removal to a shell" 0 \
  "git worktree remove --force $repo/.scratch/rm-3 && echo removed; echo x | python3 -c 'print(1)'"
run "R4: a script written to a file, not run, allowed" 0 \
  "cat > $tmp/gate.sh <<'EOF'"$'\n'"git worktree remove --force $repo/.scratch/rm-4"$'\nEOF'
run "R4: a removal inside bash -c stays refused" 2 \
  "git worktree remove --force $repo/.scratch/rm-5 && bash -c 'git worktree remove --force $repo/.scratch/rm-6'" \
  "handed to a shell"
run "R4: a removal in a heredoc fed to a shell stays refused" 2 \
  "bash <<EOF"$'\n'"git worktree remove --force $repo/.scratch/rm-5"$'\nEOF' "handed to a shell"
run "R4: a removal piped into sh stays refused" 2 \
  "echo 'git worktree remove --force $repo/.scratch/rm-5' | sh" "handed to a shell"
run "R4: a removal as an xargs argument stays refused" 2 \
  "echo $repo/.scratch/rm-5 | xargs git worktree remove --force" "xargs adds targets"
run "R4: a removal in a heredoc piped into bash stays refused" 2 \
  "cat <<EOF | bash"$'\n'"git worktree remove --force $repo/.scratch/rm-5"$'\nEOF' "handed to a shell"
run "R4: a removal in a quoted heredoc piped into sh -s stays refused" 2 \
  "cat <<'EOF' | sh -s"$'\n'"git worktree remove --force $repo/.scratch/rm-5"$'\nEOF' "handed to a shell"
run "R4: a removal in a substitution names the substitution" 2 \
  "echo \$(git worktree remove --force $repo/.scratch/rm-5)" "sits in a substitution"
run "R4: a removal in a find -exec stays refused" 2 \
  "find $repo/.scratch -maxdepth 1 -name 'rm-5' -exec git worktree remove --force {} \\;" "find runs it"

# --- R2: a literal NAME= resolved in -C and --repo. ---
RUN_CWD="$tmp" run "R2: -C \$W from a literal assignment, allowed" 0 "W=$repo; git -C \$W push origin main"
RUN_CWD="$tmp" run "R2: -C \${W} in quotes, allowed" 0 "W=$repo; git -C \"\${W}\" push origin main"
RUN_CWD="$tmp" run "R2: -C \$W resolves to the value, and a foreign one is blocked" 2 \
  "W=$fork; git -C \$W push upstream master" "swaroopg92/penpa-edit"
RUN_CWD="$tmp" run "R2: --repo \$R naming an owned repo allowed" 0 \
  "R=caneff/agent-skills; gh pr create --repo \$R --title t"
RUN_CWD="$tmp" run "R2: --repo \$R naming a foreign repo blocked" 2 \
  "R=someone-else/x; gh pr create --repo \$R --title t" "someone-else"
for shape in \
  "git -C \$W push origin main" \
  "W=$repo; read W; git -C \$W push origin main" \
  "W=$repo; for W in $fork; do git -C \$W push upstream master; done" \
  "W=\$(pwd); git -C \$W push origin main" \
  "W=repo; git -C \$W push origin main" \
  "true && W=$repo; git -C \$W push origin main" \
  "W=$repo; f() { git -C \$W push origin main; }; W=$fork; f"; do
  RUN_CWD="$tmp" run "refused: $shape" 2 "$shape" "BLOCKED"
done
run "R2: a relative -C that does not resolve stays refused" 2 "git -C gt push origin main" "cannot tell where to"

finish
