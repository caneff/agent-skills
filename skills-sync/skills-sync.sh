#!/usr/bin/env bash
# skills-sync — report (and optionally repair) drift between two skill dirs:
#   ~/.agents/skills  canonical real bodies
#   ~/.claude/skills  symlinks -> ../../.agents/skills/<name>
#
# It also lists repo-local skills under $SRC_ROOT/*/{.claude,.agents}/skills
# whose name a global skill has. Report-only: --fix never touches them.
#
# --shadows-for <dir> prints only the SHADOWS_GLOBAL lines of the repo that
# contains <dir> (a session start names those, not every repo's) and nothing else.
#
# Usage: skills-sync.sh [--fix] [--self-test] [--shadows-for <dir>]
# Dirs are overridable via AGENTS/CLAUDE/SRC_ROOT env (used by --self-test).
set -euo pipefail
shopt -s nullglob

: "${AGENTS:=$HOME/.agents/skills}"
: "${CLAUDE:=$HOME/.claude/skills}"
: "${SRC_ROOT:=$HOME/src}"

# A body Claude Code loads from the skills dir: a skill (SKILL.md) or a
# function-hook plugin (.claude-plugin/plugin.json).
is_body() { [ -d "$1" ] && { [ -f "$1/SKILL.md" ] || [ -f "$1/.claude-plugin/plugin.json" ]; }; }

scan() {
  local fix="$1" d n want tgt
  # claude/ entries: the load-bearing pattern. Must be a symlink -> ../../.agents/skills/<n>
  for d in "$CLAUDE"/*; do
    n=$(basename "$d"); want="../../.agents/skills/$n"
    if [ -L "$d" ]; then
      if ! is_body "$d"; then
        if is_body "$AGENTS/$n"; then
          # the canonical body is healthy — this link just isn't pointed at
          # it (misaimed, or its own target vanished); relinking converges
          echo "BROKEN_LINK $n"
          [ "$fix" = fix ] && ln -sfn "$want" "$d"
        elif [ -d "$AGENTS/$n" ]; then
          # canonical name exists but isn't a body (no marker, or a dangling
          # plugin.json symlink) — relinking to it never converges
          echo "NOT_A_BODY $n"
        else
          echo "BROKEN_LINK $n"
          if [ "$fix" = fix ]; then
            # no body to point at — prune the dead symlink (only ever a symlink here)
            rm "$d"; echo "  removed dead link $n" >&2
          fi
        fi
        continue
      fi
      tgt=$(readlink "$d")
      if [ "$tgt" != "$want" ]; then
        echo "WRONG_TARGET $n ($tgt)"
        if [ "$fix" = fix ]; then ln -sfn "$want" "$d"; fi
      fi
    elif is_body "$d"; then
      echo "NOT_SYMLINK $n"
      if [ "$fix" = fix ]; then
        # Refuse if a canonical body already exists — moving would clobber it
        if [ -e "$AGENTS/$n" ]; then
          echo "  skip-fix $n: $AGENTS/$n already exists, resolve by hand" >&2
        else
          mv "$d" "$AGENTS/$n"; ln -s "$want" "$d"
        fi
      fi
    fi
  done

  for d in "$AGENTS"/*; do
    is_body "$d" || continue; n=$(basename "$d")
    if [ ! -e "$CLAUDE/$n" ] && [ ! -L "$CLAUDE/$n" ]; then
      echo "NO_SYMLINK $n"
      if [ "$fix" = fix ]; then ln -s "../../.agents/skills/$n" "$CLAUDE/$n"; fi
    fi
  done
}

# A repo-local skill named like a global one can run in its place, unannounced.
shadows() {
  local d n g here="" repo root
  if [ -n "${1:-}" ]; then
    here=$(readlink -f -- "$1") || { echo "shadows not checked: cannot resolve $1" >&2; return 1; }
  fi
  if [ ! -d "$SRC_ROOT" ] || [ ! -r "$SRC_ROOT" ]; then
    echo "shadows not checked: $SRC_ROOT is not a readable directory" >&2
    return 0
  fi
  for d in "$SRC_ROOT"/*/.claude/skills/* "$SRC_ROOT"/*/.agents/skills/*; do
    is_body "$d" || continue; n=$(basename "$d")
    if [ -n "$here" ]; then
      repo=${d#"$SRC_ROOT"/}; repo=${repo%%/*}
      root=$(readlink -f -- "$SRC_ROOT/$repo") || continue
      case "$here/" in "$root/"*) ;; *) continue ;; esac
    fi
    for g in "$AGENTS/$n" "$CLAUDE/$n"; do
      is_body "$g" || continue
      # a repo link to the global body itself runs the same skill
      [ "$d" -ef "$g" ] || echo "SHADOWS_GLOBAL $n ($d)"
      break
    done
  done
}

self_test() {
  local T; T=$(mktemp -d)
  export AGENTS="$T/.agents/skills" CLAUDE="$T/.claude/skills" SRC_ROOT="$T/src"
  mkdir -p "$AGENTS" "$CLAUDE"
  mk() { mkdir -p "$1"; echo 'name: x' > "$1/SKILL.md"; }
  mkplug() { mkdir -p "$1/.claude-plugin"; echo '{}' > "$1/.claude-plugin/plugin.json"; }

  # clean: body + correct symlink (should produce nothing)
  mk "$AGENTS/ok";   ln -s "../../.agents/skills/ok" "$CLAUDE/ok"
  # NO_SYMLINK: body, no claude link
  mk "$AGENTS/nolink"
  # NOT_SYMLINK: real dir in claude, no agents body
  mk "$CLAUDE/realdir"
  # WRONG_TARGET: symlink resolves (target has SKILL.md) but points at the wrong body
  mk "$AGENTS/wrong"; ln -s "../../.agents/skills/ok" "$CLAUDE/wrong"
  # BROKEN_LINK: claude link to missing body
  ln -s "../../.agents/skills/dead" "$CLAUDE/dead"
  # clean: a function-hook plugin body (plugin.json, no SKILL.md) + correct
  # symlink; Claude Code loads these from the skills dir
  mkplug "$AGENTS/hookplug"; ln -s "../../.agents/skills/hookplug" "$CLAUDE/hookplug"
  # NO_SYMLINK for a plugin body too
  mkplug "$AGENTS/hooknolink"
  # NOT_A_BODY: claude link resolves to a directory with no marker file
  mkdir -p "$AGENTS/nomarker"; ln -s "../../.agents/skills/nomarker" "$CLAUDE/nomarker"
  # NOT_A_BODY: claude link resolves to a directory whose plugin.json is a
  # dangling symlink
  mkdir -p "$AGENTS/danglejson/.claude-plugin"
  ln -s "/no/such/target" "$AGENTS/danglejson/.claude-plugin/plugin.json"
  ln -s "../../.agents/skills/danglejson" "$CLAUDE/danglejson"
  # BROKEN_LINK, still fixable: link misaimed at a nonexistent name, but the
  # canonical body under its own real name is healthy — relinking converges,
  # so this must not be swept into NOT_A_BODY
  mk "$AGENTS/misaimed"; ln -s "../../.agents/skills/typo-nonexistent" "$CLAUDE/misaimed"

  # NO_SYMLINK on the body that sorts last, which ends scan's last loop
  mk "$AGENTS/zz-last"
  # SHADOWS_GLOBAL: a repo-local skill under either layout with a global name
  mk "$SRC_ROOT/repo-a/.claude/skills/ok"
  mk "$SRC_ROOT/repo-b/.agents/skills/nolink"
  # a global name that only ~/.claude/skills holds still counts
  mk "$SRC_ROOT/repo-b/.claude/skills/realdir"
  # not reported: a name no global skill has, a directory that is no skill, and
  # a repo link to the global body itself, which runs the same skill
  mk "$SRC_ROOT/repo-a/.claude/skills/local-only"
  mkdir -p "$SRC_ROOT/repo-a/.claude/skills/wrong"
  mkdir -p "$SRC_ROOT/repo-c/.claude/skills"; ln -s "$AGENTS/ok" "$SRC_ROOT/repo-c/.claude/skills/ok"

  local out fail=0
  run() { bash "${BASH_SOURCE[0]}" "$@"; }
  out=$(run) || { echo "FAIL: dry run exited $?"; fail=1; }
  check() { grep -q "^$1\$" <<<"$out" || { echo "FAIL: expected '$1'"; fail=1; }; }
  check "NO_SYMLINK nolink"
  check "NOT_SYMLINK realdir"
  check "WRONG_TARGET wrong (../../.agents/skills/ok)"
  check "BROKEN_LINK dead"
  grep -q " ok\$" <<<"$out" && { echo "FAIL: clean skill 'ok' was reported"; fail=1; }
  grep -q " hookplug\$" <<<"$out" && { echo "FAIL: clean plugin 'hookplug' was reported"; fail=1; }
  check "NO_SYMLINK hooknolink"
  check "NOT_A_BODY nomarker"
  check "NOT_A_BODY danglejson"
  check "BROKEN_LINK misaimed"
  local want_shadows got_shadows
  shadow_lines() { grep '^SHADOWS_GLOBAL ' <<<"$1" | sort; }
  want_shadows="SHADOWS_GLOBAL nolink ($SRC_ROOT/repo-b/.agents/skills/nolink)
SHADOWS_GLOBAL ok ($SRC_ROOT/repo-a/.claude/skills/ok)
SHADOWS_GLOBAL realdir ($SRC_ROOT/repo-b/.claude/skills/realdir)"
  got_shadows=$(shadow_lines "$out") || true
  [ "$got_shadows" = "$want_shadows" ] || { echo "FAIL: shadow report was:"; echo "$got_shadows"; fail=1; }

  local fixed out2 missing
  fixed=$(run --fix) || { echo "FAIL: --fix exited $?"; fail=1; }
  out2=$(run) || { echo "FAIL: dry run after --fix exited $?"; fail=1; }
  # no ~/src to read is said, not passed off as "no shadows"
  missing=$(SRC_ROOT="$T/no-such-dir" run 2>&1) || { echo "FAIL: run without SRC_ROOT exited $?"; fail=1; }
  grep -qF "shadows not checked: $T/no-such-dir " <<<"$missing" || { echo "FAIL: unreadable SRC_ROOT was not reported"; fail=1; }
  for code in "NO_SYMLINK nolink" "NOT_SYMLINK realdir" "WRONG_TARGET wrong (../../.agents/skills/ok)" "BROKEN_LINK misaimed"; do
    grep -q "^$code\$" <<<"$out2" && { echo "FAIL: '$code' survived --fix"; fail=1; }
  done
  [ -L "$CLAUDE/nolink" ] || { echo "FAIL: nolink symlink not created"; fail=1; }
  [ -L "$CLAUDE/realdir" ] && [ -d "$AGENTS/realdir" ] || { echo "FAIL: realdir not moved+linked"; fail=1; }
  [ "$(readlink "$CLAUDE/wrong")" = "../../.agents/skills/wrong" ] || { echo "FAIL: wrong not relinked"; fail=1; }
  [ ! -L "$CLAUDE/dead" ] || { echo "FAIL: dead symlink not removed by --fix"; fail=1; }
  grep -q " hookplug\$" <<<"$out2" && { echo "FAIL: plugin 'hookplug' reported after --fix"; fail=1; }
  [ -L "$CLAUDE/hooknolink" ] || { echo "FAIL: hooknolink symlink not created"; fail=1; }
  [ "$(readlink "$CLAUDE/misaimed")" = "../../.agents/skills/misaimed" ] || { echo "FAIL: misaimed not relinked to its healthy canonical body"; fail=1; }
  # --fix must never converge on a non-body by relinking to itself
  grep -q "^NOT_A_BODY nomarker\$" <<<"$out2" || { echo "FAIL: 'NOT_A_BODY nomarker' missing after --fix"; fail=1; }
  grep -q "^NOT_A_BODY danglejson\$" <<<"$out2" || { echo "FAIL: 'NOT_A_BODY danglejson' missing after --fix"; fail=1; }
  [ -L "$CLAUDE/nomarker" ] || { echo "FAIL: nomarker link removed by --fix"; fail=1; }
  [ -L "$CLAUDE/danglejson" ] || { echo "FAIL: danglejson link removed by --fix"; fail=1; }
  # shadows are report-only: --fix still lists them and moves nothing
  [ "$(shadow_lines "$fixed")" = "$want_shadows" ] || { echo "FAIL: --fix did not list the shadows"; fail=1; }
  [ -f "$SRC_ROOT/repo-a/.claude/skills/ok/SKILL.md" ] && [ ! -L "$SRC_ROOT/repo-a/.claude/skills/ok" ] || { echo "FAIL: --fix touched a repo-local skill"; fail=1; }

  # --shadows-for: only the repo holding the directory, nothing else printed,
  # and a repo link to the global body still no shadow
  mkdir -p "$SRC_ROOT/repo-a/sub/dir" "$SRC_ROOT/repo-b/x"
  local only
  only=$(run --shadows-for "$SRC_ROOT/repo-a/sub/dir") || { echo "FAIL: --shadows-for exited $?"; fail=1; }
  [ "$only" = "SHADOWS_GLOBAL ok ($SRC_ROOT/repo-a/.claude/skills/ok)" ] || { echo "FAIL: --shadows-for repo-a was: $only"; fail=1; }
  only=$(run --shadows-for "$SRC_ROOT/repo-c") || { echo "FAIL: --shadows-for repo-c exited $?"; fail=1; }
  [ -z "$only" ] || { echo "FAIL: repo-c linking the global body printed: $only"; fail=1; }
  only=$(run --shadows-for "$T") || { echo "FAIL: --shadows-for outside exited $?"; fail=1; }
  [ -z "$only" ] || { echo "FAIL: a directory in no repo printed: $only"; fail=1; }
  # repo-a must not match a sibling that merely shares its name as a prefix
  mkdir -p "$SRC_ROOT/repo-a-other"
  only=$(run --shadows-for "$SRC_ROOT/repo-a-other") || true
  [ -z "$only" ] || { echo "FAIL: prefix sibling matched repo-a: $only"; fail=1; }
  run --shadows-for >/dev/null 2>&1 && { echo "FAIL: --shadows-for with no dir exited 0"; fail=1; }
  # an empty dir argument is refused by the guard, not read as "here"
  only=$(run --shadows-for "" 2>&1) || true
  grep -q "usage: skills-sync.sh --shadows-for" <<<"$only" || { echo "FAIL: --shadows-for '' was not refused with the usage line"; fail=1; }
  # a repo that is itself a symlink still matches a session in its real path
  mkdir -p "$T/real/linked/.claude/skills/ok/sub"; echo 'name: x' > "$T/real/linked/.claude/skills/ok/SKILL.md"
  ln -s "$T/real/linked" "$SRC_ROOT/linked"
  for from in "$SRC_ROOT/linked" "$T/real/linked"; do
    only=$(run --shadows-for "$from") || true
    [ "$only" = "SHADOWS_GLOBAL ok ($SRC_ROOT/linked/.claude/skills/ok)" ] || { echo "FAIL: symlinked repo from $from printed: $only"; fail=1; }
  done

  rm -rf "$T"
  [ "$fail" = 0 ] && { echo "self-test OK"; return 0; } || { echo "self-test FAILED"; return 1; }
}

main() {
  case "${1:-}" in
    --self-test) self_test ;;
    --shadows-for) [ -n "${2:-}" ] || { echo "usage: skills-sync.sh --shadows-for <dir>" >&2; exit 2; }
                 shadows "$2" ;;
    --fix)       scan fix; shadows ;;
    "") scan nofix; shadows ;;
    *) echo "usage: skills-sync.sh [--fix] [--self-test] [--shadows-for <dir>]" >&2; exit 2 ;;
  esac
}
main "$@"
