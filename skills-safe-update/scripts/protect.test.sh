#!/usr/bin/env bash
# protect_skills stages and COMMITS, so a case run against the wrong tree would commit into
# whatever repo the suite was launched from (it once landed two commits on a live branch).
# Hence: every fixture is its own git repo under $WORK, fixture() points SKILLS at it and
# protect_skills cd's there itself, and the last case asserts this repo's HEAD and status
# are unchanged.
set -uo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORK=$(mktemp -d); trap 'chmod -R u+w "$WORK" 2>/dev/null; rm -rf "$WORK"' EXIT

REPO=$(command git -C "$SCRIPT_DIR" rev-parse --show-toplevel)
REPO_HEAD_BEFORE=$(command git -C "$REPO" rev-parse HEAD)
REPO_STATUS_BEFORE=$(command git -C "$REPO" status --porcelain)

export SKILLS_DIR="$WORK"
# shellcheck source=safe-update.sh
source "$SCRIPT_DIR/safe-update.sh"
set +e   # the sourced script sets -e; these tests assert on exit codes
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/../../tests/fixture-identity.sh"
fixture_env
cd "$WORK" || exit 1   # never stand in the repo, not even between cases

fails=0
ok(){ printf 'ok   %s\n' "$1"; }
bad(){ printf 'FAIL %s\n' "$1"; fails=$((fails + 1)); }
check(){ if [ "$2" = "$3" ]; then ok "$1"; else bad "$1 — expected [$2] got [$3]"; fi; }

seq_lines(){ for i in $(seq 1 10); do echo "line$i"; done; }

# Builds a skills-dir buffer in $1: a lock-era version of each named skill, your edits
# on top (PRE), then upstream's change (POST). Sets PRE/POST and SKILLS/SKILLS_DIR and
# writes the prelock (name<TAB>base tree sha) to $1/prelock. $2... are "<skill>:<local
# sed>:<upstream sed>" triples. Called in the current shell, never a subshell: the cd
# has to stick.
fixture(){
  local dir=$1; shift
  case $dir in "$WORK"/*) ;; *) bad "fixture $dir is outside $WORK"; return 1 ;; esac
  mkdir -p "$dir"; cd "$dir" || return 1
  SKILLS=$dir; export SKILLS_DIR="$dir"
  git init -q .
  local spec skill
  for spec in "$@"; do
    skill=${spec%%:*}; mkdir -p "$skill"; seq_lines > "$skill/SKILL.md"
  done
  git add -A; git commit -qm base
  : > prelock
  for spec in "$@"; do
    skill=${spec%%:*}
    printf '%s\t%s\n' "$skill" "$(git rev-parse "HEAD:$skill")" >> prelock
  done
  local BASE_C; BASE_C=$(git rev-parse HEAD)
  for spec in "$@"; do
    skill=${spec%%:*}; sed -i "$(echo "$spec" | cut -d: -f2)" "$skill/SKILL.md"
  done
  git add -A; git commit -qm local
  PRE=$(git rev-parse HEAD)
  for spec in "$@"; do
    skill=${spec%%:*}
    git checkout -q "$BASE_C" -- "$skill"
    sed -i "$(echo "$spec" | cut -d: -f3)" "$skill/SKILL.md"
  done
  # --allow-empty: the mode-only case applies its real delta after fixture() returns, so this
  # commit legitimately holds nothing; without the flag git prints "nothing to commit" into the run.
  git add -A; git commit -q --allow-empty -m upstream
  POST=$(git rev-parse HEAD)
  PRELOCK=$dir/prelock
}

fixture "$WORK/clean" "alpha:s/^line1$/line1 LOCAL/:s/^line9$/line9 UP/"
head_before=$(git rev-parse HEAD)
protect_skills "$PRE" "$POST" "$PRELOCK"
check "clean merge is detected as merged" "alpha" "${merged[*]:-}"
check "clean merge leaves nothing conflicted" "" "${conflicted[*]:-}"
if [ "$(git rev-parse HEAD)" != "$head_before" ]; then ok "clean merge commits"
else bad "clean merge commits"; fi
check "clean merge leaves a clean tree" "" "$(git status --porcelain)"

fixture "$WORK/conflict" "beta:s/^line5$/line5 LOCAL/:s/^line5$/line5 UP/"
head_before=$(git rev-parse HEAD)
protect_skills "$PRE" "$POST" "$PRELOCK"
check "conflict is detected" "beta" "${conflicted[*]:-}"
check "NOTHING is committed while a conflict stands" "$head_before" "$(git rev-parse HEAD)"
if [ -n "$(git status --porcelain)" ]; then ok "the merge is left in the working tree"
else bad "the merge is left in the working tree"; fi
if grep -q '<<<<<<<' beta/SKILL.md; then ok "markers are left for the hand merge"
else bad "markers are left for the hand merge"; fi
if git grep -q '<<<<<<<' HEAD -- beta 2>/dev/null; then bad "no markers reach a commit"
else ok "no markers reach a commit"; fi
sed -i '/^[<=>]\{7\}/d' beta/SKILL.md
git add -A && git commit -qm resolved >/dev/null 2>&1
check "resolving by hand leaves a clean tree" "" "$(git status --porcelain)"

fixture "$WORK/mixed" \
  "good:s/^line1$/line1 LOCAL/:s/^line9$/line9 UP/" \
  "bad:s/^line5$/line5 LOCAL/:s/^line5$/line5 UP/"
head_before=$(git rev-parse HEAD)
protect_skills "$PRE" "$POST" "$PRELOCK"
check "the clean skill still merged" "good" "${merged[*]:-}"
check "the conflicted one is named" "bad" "${conflicted[*]:-}"
check "a single conflict blocks the whole commit" "$head_before" "$(git rev-parse HEAD)"

fixture "$WORK/manual" "gamma:s/^line1$/line1 LOCAL/:s/^line9$/line9 UP/"
printf 'gamma' > .protected-skills   # deliberately unterminated: a hand-edited file often is
protect_skills "$PRE" "$POST" "$PRELOCK"
check "a manual entry is kept, not merged" "gamma" "${nobase[*]:-}"
check "a manual entry never merges" "" "${merged[*]:-}"
if grep -q 'line9 UP' gamma/SKILL.md; then bad "upstream delta is not applied to a kept skill"
else ok "upstream delta is not applied to a kept skill"; fi

fixture "$WORK/deleted" "eps:s/^line1$/line1 LOCAL/:s/^line9$/line9 UP/"
git rm -rq eps && git commit -qm "upstream drops the skill" && POST=$(git rev-parse HEAD)
protect_skills "$PRE" "$POST" "$PRELOCK"
check "a deleted-upstream skill is kept" "eps" "${nobase[*]:-}"
if grep -q 'line1 LOCAL' eps/SKILL.md 2>/dev/null; then ok "your copy of it survives"
else bad "your copy of it survives"; fi

fixture "$WORK/unedited" "zeta:s/^line1$/line1/:s/^line9$/line9 UP/"
protect_skills "$PRE" "$POST" "$PRELOCK"
check "an unedited skill is not protected" "" "${merged[*]:-}${conflicted[*]:-}${nobase[*]:-}"

fixture "$WORK/modeonly" "theta:s/^line1$/line1 LOCAL/:s/^line1$/line1 LOCAL/"
chmod +x theta/SKILL.md; git add -A; git commit -qm "upstream flips a mode"
POST=$(git rev-parse HEAD)
protect_skills "$PRE" "$POST" "$PRELOCK"
check "a mode-only upstream change still merges" "theta" "${merged[*]:-}"
check "and prints no empty report block" "" "$report"

fixture "$WORK/broken" "eta:s/^line1$/line1 LOCAL/:s/^line9$/line9 UP/"
chmod a-w eta
protect_skills "$PRE" "$POST" "$PRELOCK" 2>/dev/null
chmod u+w eta
check "a broken merge falls back to keeping yours" "eta" "${nobase[*]:-}"
check "a broken merge is never reported as merged" "" "${merged[*]:-}"

check "the suite left this repo's HEAD alone" \
  "$REPO_HEAD_BEFORE" "$(command git -C "$REPO" rev-parse HEAD)"
check "the suite left this repo's working tree alone" \
  "$REPO_STATUS_BEFORE" "$(command git -C "$REPO" status --porcelain)"

[ "$fails" -eq 0 ] || { echo "$fails failure(s)"; exit 1; }
echo "all protection tests passed"
