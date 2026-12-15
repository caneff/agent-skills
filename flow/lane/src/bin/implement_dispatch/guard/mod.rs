//! Hook slots, their wrappers and `install_identity_guard`.

mod pre_commit;

use super::*;
use pre_commit::*;

pub(crate) const IDENTITY_GUARD: &str = include_str!("../../../../hooks/commit-identity-guard.sh");

pub(crate) const GUARD_NAME: &str = "commit-identity-guard";

/// The stable name a displaced foreign `pre-commit` is moved to — the one
/// source for this name; the wrapper text below is built from it rather than
/// hard-coding a second copy, so the two can never drift apart.
pub(crate) const PRE_COMMIT_FOREIGN: &str = "pre-commit.foreign";

/// The pre-push half of the guard: the pre-commit guard above only
/// fires on `git commit`, so a rebase or cherry-pick that replays a commit
/// under a different identity — exactly what the lane's mandated
/// rebase-onto-default before every push can do — never goes through
/// `git commit` at all, and slips past it. This re-checks every commit about
/// to be pushed, on the same checkout-configured-email rule and the same
/// `COMMIT_IDENTITY_OVERRIDE` escape.
// Note: the installed wrapper text in `hook_wrapper` still says the
// guard's "zero-ref refusal" backs up the buffering copy. That refusal is gone
// (an empty ref list passes); the wrapper's own failed-copy exit is the net. The
// text is left as is because `is_ours` matches it byte for byte.
pub(crate) const PUSH_GUARD: &str = include_str!("../../../../hooks/commit-identity-guard-pre-push.sh");

pub(crate) const PUSH_GUARD_NAME: &str = "commit-identity-guard-pre-push";

pub(crate) const PRE_PUSH_FOREIGN: &str = "pre-push.foreign";

/// One hook slot the lane owns: its wrapper, the foreign hook moved aside, and
/// the guard the wrapper runs. `buffer_stdin` is true only for pre-push, whose
/// ref list arrives on stdin; see `hook_wrapper`.
pub(crate) struct HookSlot {
    pub(crate) slot: &'static str,
    pub(crate) foreign_name: &'static str,
    pub(crate) guard_name: &'static str,
    pub(crate) guard_content: &'static str,
    pub(crate) buffer_stdin: bool,
}

pub(crate) const HOOK_SLOTS: [HookSlot; 2] = [
    HookSlot { slot: "pre-commit", foreign_name: PRE_COMMIT_FOREIGN, guard_name: GUARD_NAME, guard_content: IDENTITY_GUARD, buffer_stdin: false },
    HookSlot { slot: "pre-push", foreign_name: PRE_PUSH_FOREIGN, guard_name: PUSH_GUARD_NAME, guard_content: PUSH_GUARD, buffer_stdin: true },
];

/// What the lane installs as a hook slot (`pre-commit`, `pre-push`). Never a
/// substring or a text match on the *foreign* hook it replaces (a hook that
/// only echoed the guard's name, called it on an unreachable branch, or
/// suppressed its exit with `|| true` all read as "invokes the guard" under
/// a substring check). The wrapper runs whatever it displaced first —
/// preserving that hook's own behavior — then always runs the guard itself,
/// outside the displaced hook's own text, so nothing in that text can
/// suppress the guard's exit code. Ownership of the slot is byte-identity
/// with this exact text — never a marker or any other text match on the
/// *current* file either: a marker-based check reopens that very hole,
/// since a foreign hook that merely carries the marker phrase in a comment
/// would then read as "ours" and skip the takeover — the guard installs
/// nowhere and never runs. A stale prior version of this text (from an
/// earlier build of the lane) is therefore foreign too and gets displaced
/// like any other hook; running it via the wrapper is harmless, since the
/// earlier pre-commit wrapper's only body was `exec
/// ".../commit-identity-guard"`. Both hook slots share this one wrapper
/// shape — the guard name and the foreign-displacement name are its only
/// per-slot parameters, plus `buffer_stdin` for pre-push. A `pre-push`
/// hook's ref list arrives on stdin, not in `"$@"` (git pre-push protocol)
/// — sharing that one stream naively between a displaced foreign hook and
/// the guard means a foreign hook that reads stdin (a real check, not only
/// a spoof) drains it before the guard ever sees a line, and the guard's
/// empty `while read` then exits 0 having refused nothing (verified with a
/// stdin-reading foreign hook: the guard saw 0 refs). `buffer_stdin` copies
/// stdin to a temp file first and feeds that file to both, so draining one
/// read cannot starve the other. `pre-commit` never gets this treatment: git
/// does not feed it anything on stdin, and reading stdin there risks hanging
/// an interactive `git commit` on the open terminal — so its wrapper, and
/// its exec of the guard, stay exactly the original two-argument-free shape
/// (byte-identical to the earlier build, which matters for `is_ours` below
/// on an already-dispatched repo).
pub(crate) fn hook_wrapper(guard_name: &str, foreign_name: &str, buffer_stdin: bool) -> String {
    let run_foreign = RUN_FOREIGN.replace("FOREIGN", foreign_name);
    if buffer_stdin {
        format!(
            "#!/bin/sh\n# lane commit-identity guard wrapper (#934, hardened against a foreign hook that only appears to call the guard — #1009). The ref list this hook receives arrives on stdin (#1006): buffered to a temp file first so a foreign hook that reads it cannot starve the guard of it. Never `exec`s the guard here (unlike the pre-commit branch below) — `exec` replaces the shell image, so the `trap ... EXIT` cleaning up the buffer would never fire on the success path and every push would leak one file in $TMPDIR. The buffering copy's own exit status is checked (#1006 review finding): a copy that fails partway (disk full, an I/O error) after writing one or more complete ref lines would otherwise hand both the foreign hook and the guard a truncated-but-nonempty ref list — the guard's zero-ref refusal never fires on that, and a replayed commit on the ref that got cut off pushes through unchecked. Fail closed instead.\ndir=\"$(dirname \"$0\")\"\nstdin_buf=\"$(mktemp)\" || exit 1\ntrap 'rm -f \"$stdin_buf\"' EXIT\ncat >\"$stdin_buf\" || {{ echo \"commit-identity-guard: could not buffer the pre-push ref list; refusing the push\" >&2; exit 1; }}\n{run_foreign}if [ -e \"$dir/{foreign_name}\" ]; then\n  run_foreign \"$@\" <\"$stdin_buf\" || exit $?\nfi\n\"$dir/{guard_name}\" \"$@\" <\"$stdin_buf\"\n"
        )
    } else {
        format!(
            "#!/bin/sh\n# lane commit-identity guard wrapper (#934, hardened against a foreign hook that only appears to call the guard — #1009)\ndir=\"$(dirname \"$0\")\"\n{run_foreign}if [ -e \"$dir/{foreign_name}\" ]; then\n  run_foreign \"$@\" || exit $?\nfi\nexec \"$dir/{guard_name}\"\n"
        )
    }
}

/// The shell function the wrapper runs a displaced hook through (#2499): a
/// shell script is run with `$0` and its arguments exactly as git called the
/// slot, so a hook that reads its own name (husky's stub picks
/// `.husky/<basename "$0">`) still finds it. A hook that is not a shell script
/// (another interpreter, a binary, no shebang) runs from its own path as before.
const RUN_FOREIGN: &str = r#"run_foreign() {
  [ "$(head -c 2 "$dir/FOREIGN")" = '#!' ] || { "$dir/FOREIGN" "$@"; return $?; }
  shebang=$(sed -n '1s/^#![[:space:]]*//p' "$dir/FOREIGN")
  interp=${shebang%% *}
  rest=
  case "$shebang" in *' '*) rest=${shebang#* } ;; esac
  if [ "${interp##*/}" = env ]; then
    interp=${rest%% *}
    case "$rest" in *' '*) rest=${rest#* } ;; *) rest= ;; esac
  fi
  case "${interp##*/}" in
    sh|bash|dash|ksh|zsh) "$interp" $rest -c "$(cat "$dir/FOREIGN")" "$0" "$@" ;;
    *) "$dir/FOREIGN" "$@" ;;
  esac
}
"#;

/// The wrapper before #2499, which ran a displaced hook from its own path.
/// Kept only to recognise that code in repos already dispatched.
fn legacy_hook_wrapper(guard_name: &str, foreign_name: &str, buffer_stdin: bool) -> String {
    if buffer_stdin {
        format!(
            "#!/bin/sh\n# lane commit-identity guard wrapper (#934, hardened against a foreign hook that only appears to call the guard — #1009). The ref list this hook receives arrives on stdin (#1006): buffered to a temp file first so a foreign hook that reads it cannot starve the guard of it. Never `exec`s the guard here (unlike the pre-commit branch below) — `exec` replaces the shell image, so the `trap ... EXIT` cleaning up the buffer would never fire on the success path and every push would leak one file in $TMPDIR. The buffering copy's own exit status is checked (#1006 review finding): a copy that fails partway (disk full, an I/O error) after writing one or more complete ref lines would otherwise hand both the foreign hook and the guard a truncated-but-nonempty ref list — the guard's zero-ref refusal never fires on that, and a replayed commit on the ref that got cut off pushes through unchecked. Fail closed instead.\ndir=\"$(dirname \"$0\")\"\nstdin_buf=\"$(mktemp)\" || exit 1\ntrap 'rm -f \"$stdin_buf\"' EXIT\ncat >\"$stdin_buf\" || {{ echo \"commit-identity-guard: could not buffer the pre-push ref list; refusing the push\" >&2; exit 1; }}\nif [ -e \"$dir/{foreign_name}\" ]; then\n  \"$dir/{foreign_name}\" \"$@\" <\"$stdin_buf\" || exit $?\nfi\n\"$dir/{guard_name}\" \"$@\" <\"$stdin_buf\"\n"
        )
    } else {
        format!(
            "#!/bin/sh\n# lane commit-identity guard wrapper (#934, hardened against a foreign hook that only appears to call the guard — #1009)\ndir=\"$(dirname \"$0\")\"\nif [ -e \"$dir/{foreign_name}\" ]; then\n  \"$dir/{foreign_name}\" \"$@\" || exit $?\nfi\nexec \"$dir/{guard_name}\"\n"
        )
    }
}

/// Writes `text` to `path` as an executable, via temp file + rename so a
/// commit racing the write never runs a truncated script, and never a window
/// where `path` is briefly absent: `rename` replaces it in one step,
/// whatever was there before. Verifies the bit stuck rather than assuming
/// `set_permissions` and the filesystem agree.
pub(crate) fn write_executable(path: &Path, text: &str) -> Result<(), String> {
    let tmp = path.with_file_name(format!("{}.lane-{}", path.file_name().and_then(|n| n.to_str()).unwrap_or("hook"), std::process::id()));
    lane::atomic::replace(path, &tmp, text.as_bytes(), Some(0o755), |_| {}).map_err(|e| format!("cannot install {}: {e}", path.display()))?;
    let mode = std::fs::metadata(path).map_err(|e| format!("cannot stat {}: {e}", path.display()))?.permissions().mode();
    if mode & 0o111 == 0 {
        return Err(format!("installed {} but it is not executable (mode {mode:o})", path.display()));
    }
    Ok(())
}

/// True when `found` is `wrapper`, or differs from it only in the wording of
/// the lane's comment on line 2: the same code, installed by a build that
/// described it otherwise. Displacing that copy to the foreign name would make
/// it run the foreign name, itself.
pub(crate) fn is_this_wrapper(found: &[u8], wrapper: &str) -> bool {
    let code = |text: &[u8]| text.split(|&b| b == b'\n').skip(2).map(<[u8]>::to_vec).collect::<Vec<_>>();
    is_stale_lane_wrapper(found) && code(found) == code(wrapper.as_bytes())
}

/// Installs one half of the commit-identity guard (pre-commit, pre-push)
/// into the hooks dir `dir`, which the caller has already created. The
/// guard script always goes to `<dir>/<guard_name>` (refreshed in place,
/// and verified executable). `<dir>/<slot>` becomes the lane's own wrapper
/// unconditionally: whatever is there when it is not `is_this_wrapper` of
/// `hook_wrapper(guard_name, foreign_name, buffer_stdin)` is foreign — trusted by its
/// presence, never by what it claims to be — and is copied aside
/// to `<dir>/<foreign_name>` (the original left in place until
/// `write_executable`'s atomic rename replaces it, so there is never a
/// moment with no hook at that slot at all), forced executable (git silently
/// ignores a hook without the bit, and the earlier accepted-hook path never
/// checked it), and left for the wrapper to run before it always runs the
/// guard itself. A `<foreign_name>` slot already holding a *different*
/// foreign hook refuses rather than silently overwriting whatever it held —
/// that can only mean something installed a new hook over the lane's
/// wrapper since the last dispatch, and only a human can say which one
/// should survive. Worktrees share the primary's hooks dir, so one install
/// covers them all, and the call site holds the claim lock so two
/// dispatches of the same repo can't race each other's takeover. Ownership
/// is taken once: a slot that already holds the current
/// wrapper is not displaced again, so a repeat dispatch does not
/// re-displace an already-displaced hook — but it is still rewritten through
/// `write_executable`, so a lost executable bit is repaired.
pub(crate) fn install_hook_slot(dir: &str, slot: &str, foreign_name: &str, guard_name: &str, guard_content: &str, buffer_stdin: bool) -> Result<(), String> {
    let path = Path::new(dir).join(slot);
    let foreign_path = Path::new(dir).join(foreign_name);
    let wrapper = hook_wrapper(guard_name, foreign_name, buffer_stdin);
    let current = std::fs::read(&path);
    let exists = match &current {
        Ok(_) => true,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => false,
        Err(e) => return Err(format!("cannot read {}: {e}", path.display())),
    };
    // The wrapper of the build before #2499 is ours too: read as foreign it is
    // displaced onto the foreign name, and its code runs that name, itself.
    let legacy = legacy_hook_wrapper(guard_name, foreign_name, buffer_stdin);
    let is_ours = current.as_ref().is_ok_and(|b| is_this_wrapper(b, &wrapper) || is_this_wrapper(b, &legacy));
    if exists && !is_ours {
        let foreign_bytes = current.as_ref().expect("exists implies Ok");
        match std::fs::read(&foreign_path) {
            Ok(already_there) if &already_there != foreign_bytes => {
                return Err(format!(
                    "{} already holds a different foreign hook than the one now at {}; something installed a new {slot} here since the last dispatch — resolve by hand (merge or remove {}) before dispatching again",
                    foreign_path.display(),
                    path.display(),
                    foreign_path.display()
                ));
            }
            Ok(_) => {}
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => {}
            Err(e) => return Err(format!("cannot read {}: {e}", foreign_path.display())),
        }
        std::fs::write(&foreign_path, foreign_bytes).map_err(|e| format!("cannot copy {} aside to {}: {e}", path.display(), foreign_path.display()))?;
        let mut perms =
            std::fs::metadata(&foreign_path).map_err(|e| format!("cannot stat {}: {e}", foreign_path.display()))?.permissions();
        perms.set_mode(0o755);
        std::fs::set_permissions(&foreign_path, perms).map_err(|e| format!("cannot chmod {}: {e}", foreign_path.display()))?;
        safe_println!(
            "implement-dispatch: took ownership of {} — the foreign hook that was there is preserved, executable, at {}",
            path.display(),
            foreign_path.display()
        );
    }
    write_executable(&Path::new(dir).join(guard_name), guard_content)?;
    write_executable(&path, &wrapper)?;
    Ok(())
}

/// When `core.hooksPath` is set for `primary`, the sentence naming it, where
/// it came from and the command that unsets it: git resolves the hooks dir
/// to that path, so a value left over from another environment
/// (`/home/agent/.git-no-hooks`) fails as a bare permission error. `None`
/// when it is not set or the lookup fails — the refusal then stands as it
/// was.
pub(crate) fn hooks_path_hint(primary: &str) -> Option<String> {
    let text = quiet_stdout_bounded(
        "git",
        &["-C", primary, "config", "--show-origin", "--show-scope", "--get", "core.hooksPath"],
        git_query_timeout(),
    )
    .ok()??;
    let mut cols = text.trim_end().splitn(3, '\t');
    let (scope, origin, value) = (cols.next()?, cols.next()?, cols.next()?);
    let quoted = format!("'{}'", primary.replace('\'', "'\\''"));
    let unset = match scope {
        "local" => format!("git -C {quoted} config --unset core.hooksPath"),
        "worktree" => format!("git -C {quoted} config --worktree --unset core.hooksPath"),
        "global" => "git config --global --unset core.hooksPath".to_string(),
        "system" => "sudo git config --system --unset core.hooksPath".to_string(),
        _ => return Some(format!("core.hooksPath is set to {value} ({scope}, {origin}) and cannot be unset from a config file")),
    };
    Some(format!("core.hooksPath is set to {value} ({scope}, {origin}); if that path belongs to another environment, unset it: {unset}"))
}

pub(crate) fn with_hooks_path_hint(msg: String, primary: &str) -> String {
    match hooks_path_hint(primary) {
        Some(hint) => format!("{msg} — {hint}"),
        None => msg,
    }
}

/// Proves `dir` takes a new file by writing and removing one, so a hooks dir
/// that exists but is not ours to write (another user's, a read-only mount)
/// refuses here with the hint rather than later as a bare `cannot install`.
pub(crate) fn hooks_dir_is_writable(dir: &str) -> std::io::Result<()> {
    let probe = Path::new(dir).join(format!(".lane-probe-{}", std::process::id()));
    std::fs::write(&probe, b"")?;
    std::fs::remove_file(&probe)
}

/// Proves the hooks git runs in the worktree `wt` are the guard (#2421). The
/// install goes to the hooks dir the primary checkout resolves; a relative
/// `core.hooksPath` or a config that differs by worktree sends the worker's
/// commits to another one, where nothing checks them.
pub(crate) fn check_worktree_hooks(wt: &str) -> Result<(), String> {
    let dir = quiet_stdout_bounded("git", &["-C", wt, "rev-parse", "--path-format=absolute", "--git-path", "hooks"], git_query_timeout())?
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
        .ok_or_else(|| with_hooks_path_hint(format!("cannot resolve the hooks dir of {wt}"), wt))?;
    let fault = |name: &str, is_it: &dyn Fn(&[u8]) -> bool| {
        let path = Path::new(&dir).join(name);
        match (std::fs::metadata(&path), std::fs::read(&path)) {
            (Ok(m), Ok(_)) if m.permissions().mode() & 0o111 == 0 => Some("is not executable".to_string()),
            (Ok(_), Ok(b)) if !is_it(&b) => Some("is not the lane's".to_string()),
            (Ok(_), Ok(_)) => None,
            (Err(e), _) | (_, Err(e)) => Some(format!("cannot be read ({e})")),
        }
    };
    for &HookSlot { slot, foreign_name, guard_name, guard_content, buffer_stdin } in &HOOK_SLOTS {
        let wrapper = hook_wrapper(guard_name, foreign_name, buffer_stdin);
        let found = fault(slot, &|b| is_this_wrapper(b, &wrapper))
            .map(|why| (slot, why))
            .or_else(|| fault(guard_name, &|b| b == guard_content.as_bytes()).map(|why| (guard_name, why)));
        if let Some((name, why)) = found {
            let msg = format!("{dir}/{name} {why}, so the commit-identity guard would not check a commit in {wt}");
            return Err(match relative_hooks_path(wt) {
                Some(value) => format!("{msg} — core.hooksPath is relative ({value}), so each worktree has its own hooks dir"),
                None => with_hooks_path_hint(msg, wt),
            });
        }
    }
    Ok(())
}

/// The `core.hooksPath` git reads in `dir` when it is relative: it then names a
/// different dir in every worktree.
pub(crate) fn relative_hooks_path(dir: &str) -> Option<String> {
    let value = quiet_stdout_bounded("git", &["-C", dir, "config", "--get", "core.hooksPath"], git_query_timeout()).ok()??;
    let value = value.trim();
    (!value.is_empty() && !value.starts_with('/') && !value.starts_with('~')).then(|| value.to_string())
}

/// Points the worktree `wt` at the hooks dir the primary resolves, where the
/// guard is installed (#2499), through a worktree-scoped absolute
/// `core.hooksPath` (`extensions.worktreeConfig` is set in the repo first).
/// Returns the first git call that failed, for the caller to report.
pub(crate) fn share_hooks_dir(primary: &str, wt: &str) -> std::io::Result<CommandOutput> {
    let t = git_query_timeout();
    let dir = run_timeout("git", &["-C", primary, "rev-parse", "--path-format=absolute", "--git-path", "hooks"], t)?;
    let path = dir.combined.trim().to_string();
    if !dir.success || path.is_empty() {
        return Ok(dir);
    }
    let on = run_timeout("git", &["-C", primary, "config", "extensions.worktreeConfig", "true"], t)?;
    if !on.success {
        return Ok(on);
    }
    run_timeout("git", &["-C", wt, "config", "--worktree", "core.hooksPath", &path], t)
}

/// Installs both halves of the commit-identity guard: pre-commit and
/// pre-push. The pre-commit guard alone never fires on a rebase or
/// cherry-pick that replays a commit under a different identity, and the
/// lane rebases onto the default branch before every push — so the pre-push
/// half is what actually stops a replayed foreign-email commit from ever
/// reaching `git push`, where that failure begins.
pub(crate) fn install_identity_guard(primary: &str) -> Result<(), String> {
    // Bounded so a timeout reports itself as one rather than folding into
    // the same "cannot resolve" message a real git failure already gets
    // from `quiet_stdout_timeout`.
    let dir = quiet_stdout_bounded("git", &["-C", primary, "rev-parse", "--path-format=absolute", "--git-path", "hooks"], git_query_timeout())?
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
        .ok_or_else(|| with_hooks_path_hint(format!("cannot resolve the hooks dir of {primary}"), primary))?;
    std::fs::create_dir_all(&dir)
        .and_then(|()| hooks_dir_is_writable(&dir))
        .map_err(|e| with_hooks_path_hint(format!("cannot use {dir} as the hooks dir: {e}"), primary))?;
    let with_config = has_pre_commit_config(primary);
    if with_config {
        // Every slot is checked before any is written, so a refusal on pre-push
        // does not leave pre-commit half installed.
        for &HookSlot { slot, foreign_name, guard_name, buffer_stdin, .. } in &HOOK_SLOTS {
            if let Some(refusal) = pre_commit_takeover(&dir, slot) {
                return Err(refusal);
            }
            check_pre_commit_runner(&dir, slot, foreign_name, guard_name, buffer_stdin)?;
        }
    }
    for &HookSlot { slot, foreign_name, guard_name, guard_content, buffer_stdin } in &HOOK_SLOTS {
        if with_config {
            install_pre_commit_runner(&dir, slot, foreign_name, guard_name, buffer_stdin)?;
        } else {
            remove_stale_pre_commit_runner(&dir, slot, foreign_name);
        }
        install_hook_slot(&dir, slot, foreign_name, guard_name, guard_content, buffer_stdin)?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    /// Each way a hook in the worktree can be there and still not be the guard
    /// (#2421).
    #[test]
    fn the_worktree_check_refuses_every_hook_that_is_not_the_guard() {
        use std::os::unix::fs::PermissionsExt;
        let repo = std::env::temp_dir().join(format!("lane-hooks-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&repo);
        let dir = repo.to_str().unwrap().to_string();
        assert!(std::process::Command::new("git").args(["init", "-q", &dir]).status().unwrap().success());
        let hooks = repo.join(".git/hooks");
        super::install_identity_guard(&dir).unwrap();
        super::check_worktree_hooks(&dir).unwrap();

        for name in ["pre-commit", "pre-push", "commit-identity-guard", "commit-identity-guard-pre-push"] {
            let path = hooks.join(name);
            let good = std::fs::read(&path).unwrap();
            std::fs::write(&path, "#!/bin/sh\nexit 0\n").unwrap();
            let why = super::check_worktree_hooks(&dir).unwrap_err();
            assert!(why.contains(&format!("{name} is not the lane's")), "{why}");
            std::fs::write(&path, good).unwrap();

            std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o644)).unwrap();
            let why = super::check_worktree_hooks(&dir).unwrap_err();
            assert!(why.contains(&format!("{name} is not executable")), "{why}");
            std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o755)).unwrap();
        }
        super::check_worktree_hooks(&dir).unwrap();
        std::fs::remove_dir_all(&repo).unwrap();
    }
}
