//! Moving e2e evidence out of a worktree before it is removed.

use super::*;

impl Cleanup {
    /// `--keep-e2e-artifacts` (#2141), the read half: every ignored file
    /// under `e2e-artifacts/` leaves `ignored` for `kept`, approved to be moved
    /// by `keep_files` once the guards have all passed, so nothing moves for a
    /// removal that is then refused. Everything else ignored stays in `ignored`
    /// and refuses as before. A nested worktree's files are never kept. False
    /// refuses: a destination that already exists, or cannot be read, would be
    /// written over.
    pub(super) fn plan_keep(&self, wt: &str, primary: &str, files: &mut WorktreeFiles) -> bool {
        if !files.nested.is_empty() {
            return true;
        }
        let (kept, rest): (Vec<String>, Vec<String>) = std::mem::take(&mut files.ignored).into_iter().partition(|f| e2e_rest(f).is_some());
        files.ignored = rest;
        let dest = keep_dest(wt, primary);
        for f in &kept {
            let to = dest.join(e2e_rest(f).unwrap_or_default());
            let why = match to.symlink_metadata() {
                Ok(_) => "already exists",
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => continue,
                Err(_) => "could not be read",
            };
            eprintln!("merge-cleanup: refusing to remove {wt} — --keep-e2e-artifacts: {} {why}; nothing was moved", to.display());
            return false;
        }
        files.kept = kept;
        true
    }

    /// `--keep-e2e-artifacts`, the move half, run after every guard: each
    /// file in `kept` goes to `<primary>/e2e-artifacts/<worktree dir>-worktree/`
    /// at its path below `e2e-artifacts/`. Not all-or-nothing: a failure
    /// partway says how many files had already moved and where, and refuses
    /// the removal. A dry run names the move and makes it not.
    pub(super) fn keep_files(&self, wt: &str, primary: &str, kept: &[String]) -> bool {
        let dest = keep_dest(wt, primary);
        if self.dry {
            safe_println!("would keep {} ignored file(s) from {wt} in {}: {}", kept.len(), dest.display(), first_names(kept));
            return true;
        }
        for (done, f) in kept.iter().enumerate() {
            let (from, to) = (Path::new(wt).join(f), dest.join(e2e_rest(f).unwrap_or_default()));
            let moved = to.parent().map_or(Ok(()), std::fs::create_dir_all).and_then(|()| move_file(&from, &to));
            if let Err(e) = moved {
                eprintln!(
                    "merge-cleanup: refusing to remove {wt} — --keep-e2e-artifacts: could not move {} to {}: {e}; {done} of {} file(s) were already moved into {}",
                    from.display(),
                    to.display(),
                    kept.len(),
                    dest.display()
                );
                return false;
            }
        }
        safe_println!("kept {} ignored file(s) from {wt} in {}: {}", kept.len(), dest.display(), first_names(kept));
        true
    }
}

/// Move `from` to `to`, never over a file already there: rename, else copy
/// then remove (two filesystems). A source that cannot be removed after the
/// copy takes the copy back out, so the file is never in both places.
fn move_file(from: &Path, to: &Path) -> std::io::Result<()> {
    if to.symlink_metadata().is_ok() {
        return Err(std::io::Error::new(std::io::ErrorKind::AlreadyExists, "the destination already exists"));
    }
    if std::fs::rename(from, to).is_ok() {
        return Ok(());
    }
    std::fs::copy(from, to)?;
    std::fs::remove_file(from).inspect_err(|_| {
        let _ = std::fs::remove_file(to);
    })
}

/// The ignored path `f` under `e2e-artifacts/`, as `--keep-e2e-artifacts`
/// moves it: its path below that directory. None for anything else, and for
/// an ignored directory the walk could not read (a trailing `/`).
pub(super) fn e2e_rest(f: &str) -> Option<&str> {
    f.strip_prefix("e2e-artifacts/").filter(|r| !r.is_empty() && !f.ends_with('/'))
}

/// Where `--keep-e2e-artifacts` puts the worktree's evidence.
fn keep_dest(wt: &str, primary: &str) -> std::path::PathBuf {
    let name = Path::new(wt).file_name().map_or_else(String::new, |n| n.to_string_lossy().into_owned());
    Path::new(primary).join("e2e-artifacts").join(format!("{name}-worktree"))
}
