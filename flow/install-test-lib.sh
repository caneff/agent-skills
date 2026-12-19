#!/usr/bin/env bash
# Sourced by install.test.sh and install-host.test.sh: a scratch $tmp removed
# on exit, stubs on PATH, and scratch_repo. The caller sets $root first.

# TMPDIR pinned to /tmp: the herdr-toast-install refusal case in
# install.test.sh depends on every scratch repo living under /tmp, and a
# caller's own TMPDIR would move them elsewhere without any of that file's
# other behavior changing.
tmp=$(TMPDIR=/tmp mktemp -d)
trap 'rm -rf "$tmp"' EXIT
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES
# scratch HOMEs have no ~/src, which install-check.sh reads for shadowing skills
export SRC_ROOT="$tmp/src"; mkdir -p "$SRC_ROOT"

# herdr-toast-install's happy path writes the real Windows registry via
# reg.exe. Stub it (and the powershell.exe/wslpath it also shells out to) on
# PATH ahead of the real ones so no run of either suite can reach the registry,
# regardless of whether $tmp actually resolves under /tmp — herdr-toast-install
# is exercised for real in install.test.sh (case: toast success), not only in
# its own fixture test.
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

# Every case installs from its own scratch repo: a copy of flow/ plus the
# tests/all.sh install.sh's pre-push cleanup looks for, git-init'd with no
# commits, and a no-op backup-sync.sh (--restore writes to absolute live paths,
# the Windows VS Code settings, not $HOME, so the real one is not a no-op).
scratch_repo() {
  local dir="$1"
  mkdir -p "$dir/tests"
  cp -r "$root/flow" "$dir/flow"
  rm -rf "$dir/flow/lane/target" # a build cache, not part of the source
  cp "$root/tests/all.sh" "$dir/tests/all.sh"
  cp -r "$root/skills-sync" "$dir/skills-sync" # install-check.sh reads the shadow check beside flow/
  git -C "$dir" init -q
  printf '#!/usr/bin/env bash\nexit 0\n' > "$dir/flow/backup-sync.sh"
  # The tracked BASH_ENV names the real checkout; this repo is its own.
  jq --arg p "$dir/flow/bin/wsl-interop-repoint.sh" '.env.BASH_ENV=$p' \
    "$root/flow/claude/settings.json" > "$dir/flow/claude/settings.json"
}
