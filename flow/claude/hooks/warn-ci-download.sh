#!/bin/bash
# PostToolUse hook on Edit, Write and MultiEdit: run ci-downloads' checker on
# an edited workflow, action or local gate file, in any repo, and answer
# its findings as additionalContext (#2053, #2584). It warns and never
# blocks: always exit 0, and never a permission decision. A check that could
# not run is said too, so silence only ever means the file was read and is
# clean, or is not one this hook reads.

say() { jq -n --arg c "$1" '{hookSpecificOutput: {hookEventName: "PostToolUse", additionalContext: $c}}'; exit 0; }
command -v jq >/dev/null 2>&1 || {
  printf '%s\n' '{"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": "warn-ci-download: jq is not on PATH, so this edit was not checked for per-run downloads."}}'
  exit 0
}

path=$(jq -r '.tool_input.file_path // ""' 2>/dev/null) \
  || say "warn-ci-download: the hook input could not be read, so this edit was not checked for per-run downloads."
case "$path" in
  */.github/workflows/*.yml | */.github/workflows/*.yaml) ;;
  # Under actions/ GitHub runs steps from an `action.yml` alone.
  */.github/actions/*/action.yml | */.github/actions/*/action.yaml) ;;
  # Local gates, as ci-downloads/gatefiles.py's `is_gate` names them.
  *.just) ;;
  *)
    folder=${path%/*}
    name=${path##*/}
    case "${folder##*/}/$name" in
      tests/*.sh | hooks/*.sh | .githooks/*.sh | .husky/*.sh) ;;
      .githooks/* | .husky/*)
        [[ $name =~ ^((pre|post|prepare)-[a-z-]+|commit-msg|applypatch-msg|update)$ ]] || exit 0 ;;
      *) [[ ${name,,} == justfile || ${name,,} == .justfile ]] || exit 0 ;;
    esac
    ;;
esac

# repo_root/ci-downloads/audit.py, repo_root three levels up from this hook's
# real location.
root=$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../../.." && pwd)
err=$(mktemp) || err=/dev/null
limit=${CI_DOWNLOAD_TIMEOUT:-10} # under the 15 s settings.json gives the hook
found=$(timeout "$limit" python3 "$root/ci-downloads/audit.py" "$path" 2>"$err")
rc=$?
why=$(cat "$err" 2>/dev/null)
[ "$err" = /dev/null ] || rm -f "$err"
[ "$rc" = 124 ] && why="timed out after $limit s"
# Exit 1 is also a crashed Python: only printed findings make it a warning.
[ "$rc" = 1 ] && [ -z "$found" ] && rc="1, with no findings"
case $rc in
  # Exit 0 prints only the check-by-eye list: quoted strings, no findings.
  0) [ -z "$found" ] && exit 0
     say "warn-ci-download: no finding, but a quoted string below begins with a download command. If it runs, it downloads on every run; a reader decides (rules: $root/ci-downloads/SKILL.md):"$'\n'"$found" ;;
  1) say "A CI step or local gate downloads a tool on every run (warn-ci-download; the edit stands). Install it as a pinned dependency (in CI, or cache it with actions/cache and an \`if:\` on its cache-hit), or mark it \`# ci-download-ok: <reason>\` (rules: $root/ci-downloads/SKILL.md):"$'\n'"$found" ;;
  *) say "warn-ci-download: $path was not checked for per-run downloads (checker exit $rc): $why" ;;
esac
