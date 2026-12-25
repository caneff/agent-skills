#!/usr/bin/env bash
# Sourced by install.test.sh and install-host.test.sh: a scratch $tmp removed
# on exit, stubs on PATH, and scratch_repo. The caller sets $root first.

# TMPDIR pinned to /tmp: install.test.sh's herdr-toast-install refusal case
# needs every scratch repo under /tmp.
tmp=$(TMPDIR=/tmp mktemp -d)
trap 'rm -rf "$tmp"' EXIT
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES
# scratch HOMEs have no ~/src, which install-check.sh reads for shadowing skills
export SRC_ROOT="$tmp/src"; mkdir -p "$SRC_ROOT"

# herdr-toast-install's happy path writes the real Windows registry via
# reg.exe, and install.test.sh runs it for real (case: toast success). Stubbed
# on PATH so no run can reach the registry, wherever $tmp resolves.
stub="$tmp/stub"
mkdir -p "$stub"
for x in reg.exe powershell.exe systemctl; do
  cat > "$stub/$x" <<'STUB'
#!/usr/bin/env bash
exit 0
STUB
done
cat > "$stub/wslpath" <<'STUB'
#!/usr/bin/env bash
printf '\\\\wsl.localhost\\stub%s\n' "$(printf '%s' "$2" | tr / '\\')"
STUB
chmod +x "$stub/"*
PATH="$stub:$PATH"

# A copy of flow/ plus the tests/all.sh install.sh's pre-push cleanup looks
# for, and a no-op backup-sync.sh: the real one's --restore writes to absolute
# live paths (the Windows VS Code settings), not $HOME.
scratch_repo() {
  local dir="$1"
  mkdir -p "$dir/tests"
  cp -r "$root/flow" "$dir/flow"
  rm -rf "$dir/flow/lane/target"
  cp "$root/tests/all.sh" "$dir/tests/all.sh"
  cp -r "$root/skills-sync" "$dir/skills-sync" # install-check.sh reads the shadow check beside flow/
  git -C "$dir" init -q
  printf '#!/usr/bin/env bash\nexit 0\n' > "$dir/flow/backup-sync.sh"
  # The tracked BASH_ENV names the real checkout; this repo is its own.
  jq --arg p "$dir/flow/bin/wsl-interop-repoint.sh" '.env.BASH_ENV=$p' \
    "$root/flow/claude/settings.json" > "$dir/flow/claude/settings.json"
}
