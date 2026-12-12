#!/usr/bin/env bash
# Contract test for install.sh's hook handling: run it from a scratch clone
# with HOME pointed at a scratch dir, so nothing live is touched. Asserts the
# retired pre-push symlink (tests/all.sh) is removed and never re-created —
# the merge gate (the command AGENTS.md's `## End-to-end seam` section names)
# is where tests/all.sh runs.
# Run: bash flow/install.test.sh
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="$(cd "$here/.." && pwd)"
# The lane builds below reuse the shared, locked target dir, not a cold one per
# scratch HOME (#1950): re-run this file inside tests/lane-cargo.sh. A
# CARGO_TARGET_DIR already set (the wrapper's own export) runs it as it is.
[ -n "${CARGO_TARGET_DIR:-}" ] || exec bash "$root/tests/lane-cargo.sh" "$root/flow/lane/Cargo.toml" -- bash "${BASH_SOURCE[0]}" "$@"

# TMPDIR pinned to /tmp: the herdr-toast-install refusal case below depends on
# every scratch repo living under /tmp, and a caller's own TMPDIR would move
# them elsewhere without any of this file's other behavior changing.
tmp=$(TMPDIR=/tmp mktemp -d)
trap 'rm -rf "$tmp"' EXIT
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES

# herdr-toast-install's happy path writes the real Windows registry via
# reg.exe. Stub it (and the powershell.exe/wslpath it also shells out to) on
# PATH ahead of the real ones so no run in this file can reach the registry,
# regardless of whether $tmp actually resolves under /tmp — herdr-toast-install
# is exercised for real below (case: toast success), not only in its own
# fixture test.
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

# cargo install (run by lane-install.sh) needs its own real cache — captured
# before HOME is overridden below — so a scratch HOME does not force a
# from-scratch, possibly offline, rebuild of every dependency.
export CARGO_HOME="${CARGO_HOME:-$HOME/.cargo}" RUSTUP_HOME="${RUSTUP_HOME:-$HOME/.rustup}"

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
  git -C "$dir" init -q
  printf '#!/usr/bin/env bash\nexit 0\n' > "$dir/flow/backup-sync.sh"
  # The tracked BASH_ENV names the real checkout; this repo is its own.
  jq --arg p "$dir/flow/bin/wsl-interop-repoint.sh" '.env.BASH_ENV=$p' \
    "$root/flow/claude/settings.json" > "$dir/flow/claude/settings.json"
}

repo="$tmp/repo"
scratch_repo "$repo"
ln -s "$repo/flow/../tests/all.sh" "$repo/.git/hooks/pre-push"

# An earlier install linked merge-cleanup to the bash script this repo no
# longer has; the install must replace that dangling link with the binary.
mkdir -p "$tmp/home/.local/bin"
ln -s "$repo/flow/bin/merge-cleanup" "$tmp/home/.local/bin/merge-cleanup"

# lane-install.sh records the sha it built from at ~/.local/state/lane/build-sha,
# and merge-cleanup reads it as the baseline for "has flow/lane changed since the
# installed binaries were built". This scratch repo has no commits, so HEAD does
# not resolve: the install must still succeed, and must leave no record rather
# than a stale sha or the literal "HEAD" that `git rev-parse` echoes on failure.
sha_file="$tmp/home/.local/state/lane/build-sha"
mkdir -p "$(dirname "$sha_file")"
printf '%s\n' deadbeef > "$sha_file"

fails=0
out=$(HOME="$tmp/home" bash "$repo/flow/install.sh" 2>&1) || { echo "FAIL install.sh exited non-zero"; printf '%s\n' "$out"; fails=1; }

if [ ! -e "$sha_file" ]; then
  echo "PASS an unresolvable HEAD clears the build-sha record instead of recording a bad one"
else
  echo "FAIL build-sha left behind for an unresolvable HEAD: $(cat "$sha_file")"; fails=1
fi

if [ -e "$repo/.git/hooks/pre-push" ] || [ -L "$repo/.git/hooks/pre-push" ]; then
  echo "FAIL .git/hooks/pre-push still present after install"; fails=1
else
  echo "PASS stale pre-push hook removed"
fi
# claude/settings.json is symlinked, not copy-only: a PR that edits the repo
# file must take effect live without a backup-sync round trip.
if [ -L "$tmp/home/.claude/settings.json" ] \
   && [ "$(readlink "$tmp/home/.claude/settings.json")" = "$repo/flow/claude/settings.json" ]; then
  echo "PASS claude/settings.json symlinked under the scratch HOME"
else
  echo "FAIL claude/settings.json not symlinked under the scratch HOME: $(ls -la "$tmp/home/.claude/settings.json" 2>&1)"; fails=1
fi
if [ -L "$tmp/home/.gemini/config/plugins/chris-flow" ] \
   && [ "$(readlink "$tmp/home/.gemini/config/plugins/chris-flow")" = "$repo/flow/agy" ]; then
  echo "PASS agy plugin symlinked under the scratch HOME"
else
  echo "FAIL agy plugin not symlinked under the scratch HOME: $(ls -la "$tmp/home/.gemini/config/plugins/chris-flow" 2>&1)"; fails=1
fi
dispatch_out=$(HOME="$tmp/home" "$tmp/home/.local/bin/implement-dispatch" --repo "$tmp/nowhere" 1 2>&1)
if [ -x "$tmp/home/.local/bin/implement-dispatch" ] && [ ! -L "$tmp/home/.local/bin/implement-dispatch" ] \
   && [ ! -e "$tmp/home/.local/bin/lane-fake" ] \
   && printf '%s' "$dispatch_out" | grep -q "worktree list --porcelain failed"; then
  echo "PASS implement-dispatch installed as a real binary, and the fake is never installed"
else
  echo "FAIL implement-dispatch not installed correctly: $dispatch_out"; fails=1
fi
cleanup_out=$(HOME="$tmp/home" "$tmp/home/.local/bin/merge-cleanup" --repo "$tmp/nowhere" x 2>&1)
if [ -x "$tmp/home/.local/bin/merge-cleanup" ] && [ ! -L "$tmp/home/.local/bin/merge-cleanup" ] \
   && printf '%s' "$cleanup_out" | grep -q "not a git repo"; then
  echo "PASS merge-cleanup installed as a real binary"
else
  echo "FAIL merge-cleanup not installed correctly: $cleanup_out"; fails=1
fi
if [ -L "$tmp/home/.local/bin/job-run" ]; then
  echo "PASS job-run linked onto PATH under the scratch HOME"
else
  echo "FAIL bin/job-run not linked under the scratch HOME"; fails=1
fi
# #1942: no hook is linked into ~/.claude/hooks: settings.json calls each by its
# repo path, so a hook is live exactly when its entry is.
linked=$(find "$tmp/home/.claude/hooks" -type l 2>/dev/null)
if [ -z "$linked" ]; then
  echo "PASS no repo hook is linked under the scratch HOME's ~/.claude/hooks"
else
  echo "FAIL install.sh linked hooks again: $linked"; fails=1
fi
# A link an earlier install made is removed; a file install.sh did not make stays.
mkdir -p "$tmp/home/.claude/hooks"
ln -s "$repo/flow/claude/hooks/worker-dirty-stop.sh" "$tmp/home/.claude/hooks/worker-dirty-stop.sh"
printf 'mine\n' > "$tmp/home/.claude/hooks/herdr-agent-state.sh"
printf 'mine\n' > "$tmp/home/.claude/hooks/refresh-landed.sh"  # a real file under a retired name
HOME="$tmp/home" bash "$repo/flow/install.sh" >/dev/null 2>&1
if [ ! -e "$tmp/home/.claude/hooks/worker-dirty-stop.sh" ] && [ ! -L "$tmp/home/.claude/hooks/worker-dirty-stop.sh" ] \
   && [ -f "$tmp/home/.claude/hooks/herdr-agent-state.sh" ] \
   && [ -f "$tmp/home/.claude/hooks/refresh-landed.sh" ] && [ ! -L "$tmp/home/.claude/hooks/refresh-landed.sh" ]; then
  echo "PASS install.sh removes the old hook links and leaves a real file alone"
else
  echo "FAIL stale hook link handling: $(ls -la "$tmp/home/.claude/hooks" 2>&1)"; fails=1
fi
if [ -L "$tmp/home/.local/bin/job-run" ] && [ ! -e "$tmp/home/.local/bin/job-run.pre-flow" ]; then
  echo "PASS installing twice changes nothing"
else
  echo "FAIL a second install left a .pre-flow backup of its own symlink"; fails=1
fi
if [ -L "$tmp/home/.claude/agents/diff-reviewer.md" ]; then
  echo "PASS reviewer agent definition linked under the scratch HOME"
else
  echo "FAIL claude/agents/diff-reviewer.md not linked under the scratch HOME"; fails=1
fi
for r in instruction-files skill-files research-notes; do
  if [ "$(readlink "$tmp/home/.claude/rules/$r.md")" = "$repo/flow/claude/rules/$r.md" ]; then
    echo "PASS path rule $r linked under the scratch HOME"
  else
    echo "FAIL claude/rules/$r.md not linked under the scratch HOME"; fails=1
  fi
done

# The nightly backstop's user service and timer are written under the scratch
# HOME. The systemctl stub above keeps the install from touching the live user
# manager.
unit_dir="$tmp/home/.config/systemd/user"
if grep -q '^ExecStart=%h/.local/bin/backstop-nightly$' "$unit_dir/backstop.service" 2>/dev/null \
   && grep -q '^Type=oneshot$' "$unit_dir/backstop.service" \
   && [ "$(readlink "$tmp/home/.local/bin/backstop-nightly")" = "$repo/flow/bin/backstop-nightly" ]; then
  echo "PASS backstop.service runs the linked backstop-nightly"
else
  echo "FAIL backstop.service missing or wrong under the scratch HOME: $(cat "$unit_dir/backstop.service" 2>&1)"; fails=1
fi
if grep -Eq '^OnCalendar=\*-\*-\* 0[0-5]:[0-9:]+$' "$unit_dir/backstop.timer" 2>/dev/null \
   && grep -q '^Persistent=true$' "$unit_dir/backstop.timer" \
   && grep -q '^WantedBy=timers.target$' "$unit_dir/backstop.timer"; then
  echo "PASS backstop.timer is persistent and fires after midnight"
else
  echo "FAIL backstop.timer missing or wrong under the scratch HOME: $(cat "$unit_dir/backstop.timer" 2>&1)"; fails=1
fi

# The seams of the listed repos need cargo, node, npm, uv, gh, git and python3;
# the unit's PATH is replaced, so each one's directory must be on it (on this
# machine cargo is in ~/.cargo/bin, node/npm/uv/gh in ~/.local/bin, git and
# python3 in /usr/bin). powershell.exe is Windows interop, found by name only
# when its directory is on PATH; without it the PowerShell tests in the listed
# repos skip as "no powershell.exe" and the nightly is blind to them (#1800).
unit_path=$(sed -n 's/^Environment=PATH=//p' "$unit_dir/backstop.service" 2>/dev/null)
missing=""
for d in '%h/.cargo/bin' '%h/.local/bin' /usr/bin /mnt/c/Windows/System32/WindowsPowerShell/v1.0; do
  case ":$unit_path:" in *":$d:"*) ;; *) missing="$missing $d" ;; esac
done
if [ -n "$unit_path" ] && [ -z "$missing" ]; then
  echo "PASS backstop.service PATH carries the cargo, ~/.local/bin, /usr/bin and Windows PowerShell directories"
else
  echo "FAIL backstop.service PATH '$unit_path' lacks:$missing"; fails=1
fi

# herdr-toast-install is routed from install.sh, but this scratch repo sits
# under /tmp, so the toast installer refuses (by design) — the refusal must be
# reported, not swallowed, and must not abort the rest of the install. Both the
# installer's own refusal text and install.sh's own "skipped" line must show
# up: either alone could be produced by the installer not running at all (a
# missing/renamed bin/herdr-toast-install exits 127 with no "refusing:" line,
# and install.sh would still print "skipped" for it if only that string were
# checked).
if printf '%s' "$out" | grep -q 'herdr-toast-install skipped' \
   && printf '%s' "$out" | grep -q '^refusing: .*is under /tmp'; then
  echo "PASS a refused herdr-toast-install is reported"
else
  echo "FAIL install.sh did not report a refused herdr-toast-install: $out"; fails=1
fi

# The success path: with the /tmp refusal lifted (HERDR_TOAST_ALLOW_TMP=1) and
# the registry stubbed above, herdr-toast-install actually runs to completion —
# not just its by-design refusal.
succ="$tmp/succ"
scratch_repo "$succ"
out=$(HOME="$tmp/succ-home" HERDR_TOAST_ALLOW_TMP=1 bash "$succ/flow/install.sh" 2>&1) || { echo "FAIL install.sh exited non-zero with HERDR_TOAST_ALLOW_TMP=1: $out"; fails=1; }
if [ -L "$tmp/succ-home/.local/bin/herdr-focus-latest" ] \
   && [ "$(readlink "$tmp/succ-home/.local/bin/herdr-focus-latest")" = "$succ/flow/bin/herdr-focus-latest" ]; then
  echo "PASS herdr-toast-install actually links the toast scripts when it isn't refused"
else
  echo "FAIL herdr-toast-install's success path was not exercised: $out"; fails=1
fi
if printf '%s' "$out" | grep -q 'herdr-toast-install skipped'; then
  echo "FAIL install.sh reported a skip although herdr-toast-install ran to completion: $out"; fails=1
else
  echo "PASS no spurious skip message on the success path"
fi

# A non-refusal failure of herdr-toast-install must not be swallowed as a
# benign skip: install.sh still runs the rest of the install, but exits nonzero
# at the end and names the toast step.
fail="$tmp/fail"
scratch_repo "$fail"
cat > "$fail/flow/bin/herdr-toast-install" <<'STUB'
#!/usr/bin/env bash
echo "boom: something real broke" >&2
exit 1
STUB
chmod +x "$fail/flow/bin/herdr-toast-install"
# This run reaches the end of install.sh, so it also pins the call to
# install-check.sh: a failing stub must surface in install.sh's output.
printf '#!/usr/bin/env bash\necho "PROBLEM: stub-check-ran"\nexit 1\n' > "$fail/flow/install-check.sh"
out=$(HOME="$tmp/fail-home" bash "$fail/flow/install.sh" 2>&1); rc=$?
if printf '%s' "$out" | grep -q "stub-check-ran" && printf '%s' "$out" | grep -q "install-check.sh found problems"; then
  echo "PASS install.sh runs install-check.sh and reports its problems"
else
  echo "FAIL install.sh did not run or report install-check.sh (rc=$rc): $out"; fails=1
fi
if [ "$rc" -ne 0 ]; then
  echo "PASS a non-refusal herdr-toast-install failure makes install.sh exit nonzero"
else
  echo "FAIL install.sh exited 0 despite a non-refusal herdr-toast-install failure: $out"; fails=1
fi
if [ -L "$tmp/fail-home/.local/bin/job-run" ]; then
  echo "PASS later install steps still ran after the non-refusal failure"
else
  echo "FAIL later install steps did not run after the non-refusal failure: $out"; fails=1
fi
if printf '%s' "$out" | grep -q 'herdr-toast-install failed for a non-refusal reason'; then
  echo "PASS the final summary names the toast step as failed"
else
  echo "FAIL no summary naming the toast step's failure: $out"; fails=1
fi

# The installer's third refusal (a real directory at a link destination) is a
# real machine failure, not one of its two by-design skips (/tmp, linked
# worktree) — it must not be swallowed as "skipped" either.
dirref="$tmp/dirref"
scratch_repo "$dirref"
mkdir -p "$tmp/dirref-home/.local/bin/herdr-focus.vbs"
out=$(HOME="$tmp/dirref-home" HERDR_TOAST_ALLOW_TMP=1 bash "$dirref/flow/install.sh" 2>&1); rc=$?
if [ "$rc" -ne 0 ] && ! printf '%s' "$out" | grep -q 'herdr-toast-install skipped'; then
  echo "PASS the real-directory refusal is treated as a failure, not skipped"
else
  echo "FAIL the real-directory refusal was swallowed as a skip (rc=$rc): $out"; fails=1
fi

# An empty claude/agents dir leaves the literal glob; without the guard `link`
# fails it and set -e aborts the install before backup-sync.sh runs.
empty="$tmp/empty"
scratch_repo "$empty"
rm -f "$empty/flow/claude/agents"/*.md
if HOME="$empty/home" bash "$empty/flow/install.sh" >/dev/null 2>&1 \
   && [ -L "$empty/home/.claude/settings.json" ]; then
  echo "PASS an empty claude/agents dir does not abort the install"
else
  echo "FAIL an empty claude/agents dir aborted the install"; fails=1
fi

# The other half of the record: when HEAD does resolve, the install writes that
# sha, so merge-cleanup has a baseline to diff flow/lane against.
recorded="$tmp/recorded"
scratch_repo "$recorded"
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/../tests/fixture-identity.sh"
fixture_identity "$recorded" "$tmp" || exit 2
git -C "$recorded" commit -q --allow-empty -m base
head_sha=$(git -C "$recorded" rev-parse HEAD)
out=$(HOME="$recorded/home" bash "$recorded/flow/install.sh" 2>&1); rc=$?
got=$(cat "$recorded/home/.local/state/lane/build-sha" 2>/dev/null)
if [ "$rc" -ne 0 ]; then
  echo "FAIL install.sh exited non-zero for a repo with a commit (rc=$rc): $out"; fails=1
elif [ "$got" = "$head_sha" ]; then
  echo "PASS the build sha is recorded when HEAD resolves"
else
  echo "FAIL build sha recorded as '$got', want '$head_sha'"; fails=1
fi

# The record is bookkeeping, so nothing in it may abort a completed install —
# not the write, and not the mkdir that precedes it. A fresh HOME whose
# ~/.local/state cannot be written stands in for a read-only or root-owned
# state dir, or a full disk: the record's own mkdir is what fails there.
ro_home="$tmp/ro-home"
mkdir -p "$ro_home/.local"
# A regular file where the state dir should be: mkdir fails for root too, where
# a chmod would be ignored and the check would pass vacuously.
: > "$ro_home/.local/state"
out=$(HOME="$ro_home" bash "$recorded/flow/install.sh" 2>&1); rc=$?
if [ "$rc" -eq 0 ] && [ -L "$ro_home/.claude/settings.json" ]; then
  echo "PASS an unwritable state dir does not fail the install"
else
  echo "FAIL an unwritable state dir failed the install (rc=$rc): $out"; fails=1
fi

# A failing lane-install.sh (a missing cargo, a compile error) runs last and
# must not half-install everything else — it is not a gate on the rest of
# install.sh.
broken="$tmp/broken"
scratch_repo "$broken"
printf '#!/usr/bin/env bash\necho "lane-install: boom" >&2\nexit 1\n' > "$broken/flow/lane-install.sh"
out=$(HOME="$tmp/broken-home" bash "$broken/flow/install.sh" 2>&1); rc=$?
if [ "$rc" -ne 0 ] && printf '%s' "$out" | grep -q "boom" \
   && [ -L "$tmp/broken-home/.claude/settings.json" ] \
   && [ -L "$tmp/broken-home/.local/bin/job-run" ]; then
  echo "PASS a failing lane-install.sh reports loudly without half-installing the rest"
else
  echo "FAIL a failing lane-install.sh broke or silenced the rest of the install (rc=$rc): $out"; fails=1
fi

# link()'s move-aside (#1209 C3): a real file already at the destination —
# ~/.claude/settings.json on a machine that predates the symlink — is kept as
# <file>.pre-flow and replaced by the link; a second real file, with a
# .pre-flow already there, is refused rather than moved over the first backup.
# link() is read out of install.sh and run alone, so this case does not pay for
# the cargo installs a whole run makes.
lh="$tmp/linkhome"
run_link() { # run_link <commands>: link() lifted out of install.sh, run with HOME=$lh
  HOME="$lh" here="$repo/flow" bash -c 'set -euo pipefail; link_refused=""; eval "$(sed -n "/^link()/,/^}/p" "$here/install.sh")"; eval "$1"' _ "$1" 2>&1
}
mkdir -p "$lh/.claude"
printf 'legacy\n' > "$lh/.claude/settings.json"
link_out=$(run_link 'link claude/settings.json "$HOME/.claude/settings.json"') || { echo "FAIL link() failed on a real settings.json: $link_out"; fails=1; }
if [ -L "$lh/.claude/settings.json" ] && [ "$(cat "$lh/.claude/settings.json.pre-flow" 2>/dev/null)" = "legacy" ]; then
  echo "PASS a real settings.json is moved to .pre-flow and replaced by the link"
else
  echo "FAIL a real settings.json was not backed up to .pre-flow: $link_out"; fails=1
fi
rm "$lh/.claude/settings.json"
printf 'newer\n' > "$lh/.claude/settings.json"
link_out=$(run_link 'link claude/settings.json "$HOME/.claude/settings.json"; echo "link_refused=$link_refused"'); rc=$?
if [ "$rc" -eq 0 ] && printf '%s' "$link_out" | grep -q '^refusing: ' && printf '%s' "$link_out" | grep -q '^link_refused=1$' \
   && [ "$(cat "$lh/.claude/settings.json.pre-flow")" = "legacy" ] && [ "$(cat "$lh/.claude/settings.json")" = "newer" ]; then
  echo "PASS a second real file is refused, not moved over the first backup, and the install carries on"
else
  echo "FAIL the existing .pre-flow backup was clobbered, the second file lost, or the refusal was fatal (rc=$rc): $link_out"; fails=1
fi

# A real directory at ~/.gemini/config/plugins/chris-flow must be moved outside
# plugins/ (to ~/.gemini/config/chris-flow.pre-flow) so agy does not scan the
# backup as a colliding plugin; a second real directory is refused.
agy_block=$(sed -n '/^agy_plugin_dest=/,/^fi$/p' "$repo/flow/install.sh")
mkdir -p "$lh/.gemini/config/plugins/chris-flow"
printf 'old\n' > "$lh/.gemini/config/plugins/chris-flow/marker"
link_out=$(run_link "$agy_block") || { echo "FAIL agy plugin move-aside failed: $link_out"; fails=1; }
if [ -L "$lh/.gemini/config/plugins/chris-flow" ] \
   && [ "$(readlink "$lh/.gemini/config/plugins/chris-flow")" = "$repo/flow/agy" ] \
   && [ "$(cat "$lh/.gemini/config/chris-flow.pre-flow/marker" 2>/dev/null)" = "old" ] \
   && [ ! -e "$lh/.gemini/config/plugins/chris-flow.pre-flow" ]; then
  echo "PASS a real agy plugin dir is backed up outside plugins/ and replaced by the link"
else
  echo "FAIL agy plugin move-aside did not back up outside plugins/: $link_out"; fails=1
fi
rm "$lh/.gemini/config/plugins/chris-flow"
mkdir -p "$lh/.gemini/config/plugins/chris-flow"
printf 'second\n' > "$lh/.gemini/config/plugins/chris-flow/marker"
link_out=$(run_link "$agy_block; echo \"link_refused=\$link_refused\""); rc=$?
if [ "$rc" -eq 0 ] && printf '%s' "$link_out" | grep -q '^refusing: ' \
   && printf '%s' "$link_out" | grep -q '^link_refused=1$' \
   && [ "$(cat "$lh/.gemini/config/chris-flow.pre-flow/marker")" = "old" ] \
   && [ "$(cat "$lh/.gemini/config/plugins/chris-flow/marker")" = "second" ]; then
  echo "PASS a second real agy plugin dir is refused without clobbering the first backup"
else
  echo "FAIL second real agy plugin dir was not refused cleanly (rc=$rc): $link_out"; fails=1
fi

# The interop repoint: ~/.bashrc is in no repo, so install.sh carries the line
# a new herdr pane shell needs, keeps a backup of what it edits, and adds the
# line once. A real interactive bash reading that file is the proof.
br="$tmp/br"
scratch_repo "$br"
printf '#!/usr/bin/env bash\nexit 0\n' > "$br/flow/lane-install.sh"
br_home="$tmp/br-home"; mkdir -p "$br_home"
printf '# theirs\n' > "$br_home/.bashrc"
out=$(HOME="$br_home" bash "$br/flow/install.sh" 2>&1); rc=$?
if [ "$rc" -eq 0 ] && [ "$(grep -c 'wsl-interop-repoint' "$br_home/.bashrc")" = 1 ] \
   && [ "$(head -n1 "$br_home/.bashrc")" = "# theirs" ]; then
  echo "PASS install.sh appends the repoint line to an existing ~/.bashrc"
else
  echo "FAIL the repoint line was not appended (rc=$rc): $out"; fails=1
fi
if [ "$(cat "$br_home/.bashrc.pre-wsl-interop" 2>/dev/null)" = "# theirs" ]; then
  echo "PASS the ~/.bashrc edit keeps a backup"
else
  echo "FAIL no backup of ~/.bashrc"; fails=1
fi
printf '# later edit\n' >> "$br_home/.bashrc"
HOME="$br_home" bash "$br/flow/install.sh" >/dev/null 2>&1
if [ "$(grep -c 'wsl-interop-repoint' "$br_home/.bashrc")" = 1 ] \
   && [ "$(cat "$br_home/.bashrc.pre-wsl-interop")" = "# theirs" ]; then
  echo "PASS a second install adds no second line and keeps the first backup"
else
  echo "FAIL a second install changed the line count or the backup"; fails=1
fi
# The script only needs to prove it ran: a marker in place of the real one.
printf 'export REPOINT_RAN=yes\n' > "$br/flow/bin/wsl-interop-repoint.sh"
# The system bashrc may print its own lines first, so read the last of them.
got=$(HOME="$br_home" bash --rcfile "$br_home/.bashrc" -ic 'printf %s "$REPOINT_RAN"' 2>/dev/null)
if [ "${got##*$'\n'}" = yes ]; then
  echo "PASS an interactive shell reading that ~/.bashrc sources the script"
else
  echo "FAIL an interactive shell did not source the script: [$got]"; fails=1
fi
rm "$br/flow/bin/wsl-interop-repoint.sh"
# bash itself says "no job control" here with no terminal, so look for our path.
got=$(HOME="$br_home" bash --rcfile "$br_home/.bashrc" -ic 'echo started' 2>&1)
if [[ "$got" == *started ]] && [[ "$got" != *wsl-interop-repoint* ]]; then
  echo "PASS a checkout without the script still starts a silent shell"
else
  echo "FAIL a missing script broke or noised up the shell: [$got]"; fails=1
fi
nonl_home="$tmp/nonl-home"; mkdir -p "$nonl_home"
printf 'export THEIRS=1' > "$nonl_home/.bashrc"
cp "$root/flow/bin/wsl-interop-repoint.sh" "$br/flow/bin/wsl-interop-repoint.sh"
HOME="$nonl_home" bash "$br/flow/install.sh" >/dev/null 2>&1
if [ "$(head -n1 "$nonl_home/.bashrc")" = "export THEIRS=1" ] \
   && [ "$(grep -c '^\[ -r .*wsl-interop-repoint' "$nonl_home/.bashrc")" = 1 ]; then
  echo "PASS a ~/.bashrc with no last newline keeps both lines whole"
else
  echo "FAIL a ~/.bashrc with no last newline was corrupted: $(cat "$nonl_home/.bashrc")"; fails=1
fi
fresh_home="$tmp/fresh-home"
HOME="$fresh_home" bash "$br/flow/install.sh" >/dev/null 2>&1
if [ "$(grep -c 'wsl-interop-repoint' "$fresh_home/.bashrc" 2>/dev/null)" = 1 ] && [ ! -e "$fresh_home/.bashrc.pre-wsl-interop" ]; then
  echo "PASS a machine with no ~/.bashrc gets the line and no empty backup"
else
  echo "FAIL a missing ~/.bashrc was not handled"; fails=1
fi

# The Gemini usage refresh (#2252): both units are symlinks into the repo's flow/systemd/, the timer
# fires every 15 minutes, and the service runs the gate's `--refresh`.
if [ "$(readlink "$unit_dir/gemini-usage-refresh.timer")" = "$repo/flow/systemd/gemini-usage-refresh.timer" ] \
   && [ "$(readlink "$unit_dir/gemini-usage-refresh.service")" = "$repo/flow/systemd/gemini-usage-refresh.service" ] \
   && grep -q '^OnUnitActiveSec=15min$' "$unit_dir/gemini-usage-refresh.timer" \
   && grep -q '^WantedBy=timers.target$' "$unit_dir/gemini-usage-refresh.timer" \
   && grep -q '^ExecStart=.* %h/.agents/skills/implement/gemini-usage-gate.py --refresh$' "$unit_dir/gemini-usage-refresh.service"; then
  echo "PASS the gemini-usage-refresh units are linked, every 15 minutes, running the gate's --refresh"
else
  echo "FAIL the gemini-usage-refresh units are missing or wrong under the scratch HOME: $(ls -la "$unit_dir" 2>&1)"; fails=1
fi

# agy's settings.json (#2413) is seeded, never linked and never overwritten. The
# real backup-sync.sh runs here, with its one absolute live path redirected.
agys="$tmp/agys"
scratch_repo "$agys"
printf '#!/usr/bin/env bash\nexit 0\n' > "$agys/flow/lane-install.sh"
printf '#!/usr/bin/env bash\nexit 0\n' > "$agys/flow/install-check.sh"
sed 's#/mnt/c/Users/\*/AppData/Roaming/Code/User/settings.json#'"$tmp"'/agys-vscode/settings.json#' \
  "$root/flow/backup-sync.sh" > "$agys/flow/backup-sync.sh"
agy_live="$tmp/agys-home/.gemini/antigravity-cli/settings.json"
out=$(HOME="$tmp/agys-home" bash "$agys/flow/install.sh" 2>&1); rc=$?
if [ "$rc" -eq 0 ] && [ -f "$agy_live" ] && [ ! -L "$agy_live" ] \
   && cmp -s "$agy_live" "$agys/flow/agy/settings.json"; then
  echo "PASS install.sh writes a missing agy settings.json as a regular file"
else
  echo "FAIL install.sh did not seed agy settings.json (rc=$rc): $(ls -la "$agy_live" 2>&1) $out"; fails=1
fi
printf '{"agy":"live"}\n' > "$agy_live"
out=$(HOME="$tmp/agys-home" bash "$agys/flow/install.sh" 2>&1); rc=$?
if [ "$rc" -eq 0 ] && [ ! -L "$agy_live" ] && [ "$(cat "$agy_live")" = '{"agy":"live"}' ]; then
  echo "PASS install.sh leaves a live agy settings.json as it is"
else
  echo "FAIL install.sh changed the live agy settings.json (rc=$rc): $(cat "$agy_live" 2>&1) $out"; fails=1
fi

# A failed `systemctl --user enable` fails the install and says why (a timer
# that is not enabled never fires). Everything else is made to succeed, so the
# non-zero exit can only come from the unit step; a working systemctl is the
# control.
sysd="$tmp/sysd"
scratch_repo "$sysd"
printf '#!/usr/bin/env bash\nexit 0\n' > "$sysd/flow/lane-install.sh"
printf '#!/usr/bin/env bash\nexit 0\n' > "$sysd/flow/install-check.sh"
out=$(HOME="$tmp/sysd-ok-home" bash "$sysd/flow/install.sh" 2>&1); rc=$?
if [ "$rc" -ne 0 ]; then
  echo "FAIL control install with a working systemctl exited $rc: $out"; fails=1
fi
failbin="$tmp/failbin"; mkdir -p "$failbin"
printf '#!/usr/bin/env bash\n[ "$2" = enable ] && exit 1\nexit 0\n' > "$failbin/systemctl"
chmod +x "$failbin/systemctl"
out=$(PATH="$failbin:$PATH" HOME="$tmp/sysd-home" bash "$sysd/flow/install.sh" 2>&1); rc=$?
if [ "$rc" -ne 0 ] && printf '%s' "$out" | grep -q "could not enable backstop.timer" \
   && [ -L "$tmp/sysd-home/.local/bin/job-run" ]; then
  echo "PASS a failed systemctl enable fails the install and names the timer"
else
  echo "FAIL a failed systemctl enable did not fail the install (rc=$rc): $out"; fails=1
fi

[ "$fails" = 0 ] && echo "ALL PASS"
exit "$fails"
