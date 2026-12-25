//! Hook slots, their wrappers and `install_identity_guard`.

mod pre_commit;
mod wrapper;

use super::*;
use pre_commit::*;
pub(crate) use wrapper::{hook_wrapper, is_this_wrapper};
use wrapper::legacy_hook_wrapper;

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

/// The `core.hooksPath` git reads in `dir` when it is relative: it then names a
/// different dir in every worktree.
pub(crate) fn relative_hooks_path(dir: &str) -> Option<String> {
    let value = quiet_stdout_bounded("git", &["-C", dir, "config", "--get", "core.hooksPath"], git_query_timeout()).ok()??;
    let value = value.trim();
    (!value.is_empty() && !value.starts_with('/') && !value.starts_with('~')).then(|| value.to_string())
}

/// Makes a relative `core.hooksPath` absolute, so every worktree runs the
/// primary's hooks (#3228): worktrees share the primary's config, and a
/// subagent's worktree does not exist yet to take a setting of its own. Only a
/// value naming an existing directory inside `primary` is rewritten, as that
/// directory's absolute path, in the primary's local config (husky's `npm
/// install` sets `.husky/_` again; the next dispatch corrects it). Any other
/// relative value is refused, and nothing is created for it.
pub(crate) fn absolutize_hooks_path(primary: &str) -> Result<(), String> {
    let Some(value) = relative_hooks_path(primary) else { return Ok(()) };
    let refuse = || {
        format!("core.hooksPath is relative ({value}) and names no directory inside {primary}, so a subagent's worktree would not run the commit-identity guard")
    };
    let root = std::fs::canonicalize(primary).map_err(|e| format!("cannot resolve {primary}: {e}"))?;
    let Ok(dir) = std::fs::canonicalize(root.join(&value)) else { return Err(refuse()) };
    if !dir.is_dir() || !dir.starts_with(&root) || dir == root {
        return Err(refuse());
    }
    let abs = dir.to_string_lossy().into_owned();
    if !quiet_ok_bounded("git", &["-C", primary, "config", "--local", "core.hooksPath", &abs], git_query_timeout())? {
        return Err(format!("cannot rewrite core.hooksPath ({value}) in {primary}'s local config"));
    }
    // A write that git does not read back (an include after `[core]` that
    // sets the relative value again) would leave the worktree unguarded.
    let effective = quiet_stdout_bounded("git", &["-C", primary, "config", "--get", "core.hooksPath"], git_query_timeout())?;
    if effective.as_deref().map(str::trim) != Some(abs.as_str()) {
        return Err(format!("core.hooksPath was rewritten to {abs} but git still reads {effective:?} (was {value}); something later in the config sets it again"));
    }
    Ok(())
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
    // from `quiet_stdout_bounded`.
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
