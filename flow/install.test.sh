#!/usr/bin/env bash
# Contract test for install.sh's hook handling: run it from a scratch clone
# with HOME pointed at a scratch dir, so nothing live is touched. Asserts the
# retired pre-push symlink (tests/all.sh) is removed and never re-created —
# the merge gate (the command AGENTS.md's `## End-to-end seam` section names)
# is where tests/all.sh runs. The host side (systemd units, a real file at a
# link destination, ~/.bashrc) is install-host.test.sh's.
# Run: bash flow/install.test.sh
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="$(cd "$here/.." && pwd)"
# The lane builds below reuse the shared, locked target dir, not a cold one per
# scratch HOME (#1950): re-run this file inside tests/lane-cargo.sh. A
# CARGO_TARGET_DIR already set (the wrapper's own export) runs it as it is.
[ -n "${CARGO_TARGET_DIR:-}" ] || exec bash "$root/tests/lane-cargo.sh" "$root/flow/lane/Cargo.toml" -- bash "${BASH_SOURCE[0]}" "$@"

. "$here/install-test-lib.sh"

# cargo install (run by lane-install.sh) needs its own real cache — captured
# before HOME is overridden below — so a scratch HOME does not force a
# from-scratch, possibly offline, rebuild of every dependency.
export CARGO_HOME="${CARGO_HOME:-$HOME/.cargo}" RUSTUP_HOME="${RUSTUP_HOME:-$HOME/.rustup}"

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
# Linked, not copied: a PR that edits the repo file must take effect live with
# no backup-sync round trip, and --commit must never write a stale copy back.
linked() { # linked <label> <path under the scratch HOME> <path under flow/>
  if [ -L "$tmp/home/$2" ] && [ "$(readlink "$tmp/home/$2")" = "$repo/flow/$3" ]; then
    echo "PASS $1 symlinked under the scratch HOME"
  else
    echo "FAIL $1 not symlinked under the scratch HOME: $(ls -la "$tmp/home/$2" 2>&1)"; fails=1
  fi
}
linked claude/settings.json .claude/settings.json claude/settings.json
linked claude/output-styles/quill.md .claude/output-styles/quill.md claude/output-styles/quill.md
linked "agy plugin" .gemini/config/plugins/chris-flow agy
mkdir -p "$tmp/home/.cache/spec-run" && echo "{}" > "$tmp/home/.cache/spec-run/r1.json"
dispatch_out=$(HOME="$tmp/home" "$tmp/home/.local/bin/implement-dispatch" --backend claude --subagent --run r1 --repo "$tmp/nowhere" 1 2>&1)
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
ln -s "$repo/flow/claude/hooks/wrap-background-jobs.sh" "$tmp/home/.claude/hooks/wrap-background-jobs.sh"
printf 'mine\n' > "$tmp/home/.claude/hooks/herdr-agent-state.sh"
printf 'mine\n' > "$tmp/home/.claude/hooks/refresh-landed.sh"  # a real file under a retired name
HOME="$tmp/home" bash "$repo/flow/install.sh" >/dev/null 2>&1
if [ ! -e "$tmp/home/.claude/hooks/wrap-background-jobs.sh" ] && [ ! -L "$tmp/home/.claude/hooks/wrap-background-jobs.sh" ] \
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

[ "$fails" = 0 ] && echo "ALL PASS"
exit "$fails"
