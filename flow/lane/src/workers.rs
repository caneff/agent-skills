//! Controller→worker pairs: `implement-dispatch` appends one record per
//! worker it starts, keyed to the controller's own session pid, so a
//! `SessionStart` hook can restore what a `/clear` wipes from context. A
//! `/clear` kills the context, not the process — the session's pid, and this
//! sibling file beside its `~/.claude/sessions/<pid>.json` record, survive it.
//! `merge-cleanup` removes the record for a workspace once it tears it down.

mod sidecar;
pub mod adoption;

use serde::{Deserialize, Serialize};
use sidecar::{add_line, lock, non_empty_lines, open_lock, path_for, publish, sidecars};
use std::path::Path;

/// One dispatched worker, as the controller needs it back after a `/clear`:
/// enough to say what it is, what state to check, and how to clean it up —
/// never enough to re-send a brief, which this record plays no part in.
#[derive(Serialize, Deserialize, Clone, Debug, PartialEq)]
pub struct WorkerRecord {
    /// The herdr agent name the worker runs under.
    pub agent: String,
    /// Every ticket the brief named, lowest first — a clump's whole list.
    pub tickets: Vec<String>,
    pub branch: String,
    /// Absolute path to the worker's linked worktree.
    pub workspace: String,
    /// `owner/name` — what `gh pr list --repo` takes.
    pub repo: String,
    /// The full `cd ... && merge-cleanup ...` line, exactly as dispatch
    /// printed it in its own report.
    pub cleanup: String,
    pub chris_merges: bool,
    /// `date -u +%Y-%m-%dT%H:%M:%SZ` at dispatch time, or empty when that
    /// call failed — never fails the write over a clock it can't reach.
    pub dispatched_at: String,
    /// The controller session's own `/proc/<pid>/stat` starttime at dispatch
    /// time: pids are small and get reused, especially across a WSL
    /// restart, so a stale record from a dead controller must never restore
    /// into whatever session now holds that pid. `controller-restore` drops
    /// any record whose value here does not match the resuming session's
    /// own starttime. `#[serde(default)]` so a record written before this
    /// field existed decodes as empty rather than failing to parse — empty
    /// never matches a live starttime, so such a record is dropped as stale
    /// too, the conservative direction.
    #[serde(default)]
    pub proc_start: String,
}

/// `date -u +%Y-%m-%dT%H:%M:%SZ`, or empty on any failure — `dispatched_at`
/// is informational, never worth failing a dispatch over.
pub fn now_iso8601() -> String {
    std::process::Command::new("date")
        .args(["-u", "+%Y-%m-%dT%H:%M:%SZ"])
        .output()
        .ok()
        .filter(|o| o.status.success())
        .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
        .unwrap_or_default()
}

/// Appends one record for the controller session at `pid`, one record per
/// dispatch, so two dispatches racing on the same controller each add their
/// own line rather than clobbering the other's.
///
/// Under the sidecar's exclusive lock (`lock`), the whole file is read, the
/// line added, and the result published as a complete replacement
/// (`publish`) rather than appended in place: an in-place `write_all` cut
/// off after a prefix leaves an unterminated line that the next append's
/// record merges into, and `read` then skips both. A replacement cut off
/// anywhere leaves the old file whole.
pub fn append(home: &Path, pid: &str, record: &WorkerRecord) -> std::io::Result<()> {
    let path = path_for(home, pid);
    if let Some(dir) = path.parent() {
        std::fs::create_dir_all(dir)?;
    }
    let line = serde_json::to_string(record).map_err(std::io::Error::other)?;
    let _guard = lock(&path)?;
    add_line(&path, &line)
}

/// Every well-formed record for the controller session at `pid`, in the
/// order dispatch appended them. A malformed line is skipped rather than
/// failing the whole read — one bad line must not hide every other worker.
/// No file at all reads as no workers, the ordinary case for a session that
/// has never dispatched one.
///
/// Takes the sidecar's lock shared before reading, so a read waits out any
/// writer holding it exclusively. Every write now replaces the file by
/// rename, so no reader can see a torn one either way; the lock is what
/// orders a read against a read-modify-publish in progress. A lock that
/// cannot be taken falls back to reading unlocked rather than losing every
/// worker over a lock that failed for an unrelated reason — noted on stderr
/// rather than swallowed outright, since a silent fallback here is the same
/// class of failure the lock exists to remove: nothing would otherwise
/// distinguish "read while the lock could not be taken" from "no workers
/// were ever dispatched." No lock file is created for a sidecar that does
/// not exist.
pub fn read(home: &Path, pid: &str) -> Vec<WorkerRecord> {
    let path = path_for(home, pid);
    match std::fs::symlink_metadata(&path) {
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Vec::new(),
        Err(e) => {
            eprintln!("workers::read: could not stat {}, reading no workers: {e}", path.display());
            return Vec::new();
        }
        Ok(_) => {}
    }
    let _guard = match open_lock(&path).and_then(|l| l.lock_shared().map(|()| l)) {
        Ok(l) => Some(l),
        Err(e) => {
            eprintln!("workers::read: could not lock {}, reading unlocked: {e}", path.display());
            None
        }
    };
    let raw = match std::fs::read_to_string(&path) {
        Ok(raw) => raw,
        Err(e) => {
            eprintln!("workers::read: could not read {}, reading no workers: {e}", path.display());
            return Vec::new();
        }
    };
    non_empty_lines(&raw).into_iter().filter_map(|l| serde_json::from_str(l).ok()).collect()
}

/// Normalizes a workspace path for storage in, or a query against, a
/// `WorkerRecord`. `implement-dispatch` builds this path itself with
/// `PathBuf::join`; `merge-cleanup` reads one back from `git worktree list`.
/// The two are independent construction sites, and a symlinked repo root
/// makes them spell the same directory two different ways, so
/// `remove_workspace`'s exact string compare misses the match and the
/// record survives cleanup silently. Both call sites run their path through
/// this shared normalizer instead of comparing raw strings. Falls back to
/// `path` verbatim when canonicalization fails — a workspace already torn
/// down (or one that never existed) still needs a usable compare key rather
/// than losing the value.
pub fn canonical_workspace_path(path: &str) -> String {
    std::fs::canonicalize(path).ok().map(|p| p.display().to_string()).unwrap_or_else(|| path.to_string())
}

/// The controllers that dispatched the worker whose workspace holds `cwd`:
/// each `(pid, proc_start)` of a `<pid>.workers.jsonl` carrying a record
/// whose workspace is `cwd` or an ancestor of it. This is the session link
/// dispatch recorded, so a worker can name its controller by session and not
/// by a name that another session or agent may bear too (#1980).
pub fn controllers_of_workspace_holding(home: &Path, cwd: &str) -> Vec<(String, String)> {
    let Ok(dir) = std::fs::read_dir(home.join(".claude/sessions")) else { return Vec::new() };
    let cwd = canonical_workspace_path(cwd);
    let mut out = Vec::new();
    for e in dir.filter_map(Result::ok) {
        let name = e.file_name().to_string_lossy().into_owned();
        let Some(pid) = name.strip_suffix(".workers.jsonl") else { continue };
        if let Some(r) = read(home, pid).into_iter().find(|r| crate::sessions::in_tree(&cwd, &r.workspace)) {
            out.push((pid.to_string(), r.proc_start));
        }
    }
    out
}

/// Removes every record naming `workspace`, across every controller's
/// `<pid>.workers.jsonl` under `<home>/.claude/sessions` — `merge-cleanup`
/// knows only the workspace path it just tore down, not which controller
/// dispatched it, or whether that controller's session is even still alive.
/// Returns whether anything was removed. A file with records left reads back
/// as those records, in their original order; a file rewritten empty is left
/// in place, not deleted, since another dispatch may still append to it. A
/// directory that cannot be listed removes nothing rather than erroring —
/// this is best-effort bookkeeping alongside the workspace's own removal, not
/// a step `merge-cleanup` can fail over.
///
/// Holds the sidecar's exclusive lock (`lock`) across the whole
/// read-filter-publish, so an `append` cannot land between the read and
/// the publish and be discarded by it; the lock releases at the end of
/// each loop iteration. A file this run cannot lock, read or publish is
/// skipped rather than erroring, matching every other best-effort failure
/// mode here — and a failed publish leaves it whole.
pub fn remove_workspace(home: &Path, workspace: &str) -> bool {
    let mut removed_any = false;
    for (_, path) in sidecars(home) {
        let Ok(_guard) = lock(&path) else { continue };
        let Ok(raw) = std::fs::read_to_string(&path) else { continue };
        let mut kept: Vec<&str> = Vec::new();
        let mut changed = false;
        for line in non_empty_lines(&raw) {
            match serde_json::from_str::<WorkerRecord>(line) {
                Ok(r) if r.workspace == workspace => changed = true,
                _ => kept.push(line),
            }
        }
        if changed && publish(&path, &kept).is_ok() {
            removed_any = true;
        }
    }
    removed_any
}

#[cfg(test)]
pub(super) mod tests {
    use super::*;
    use tempfile::TempDir;

    pub(super) fn record(workspace: &str) -> WorkerRecord {
        WorkerRecord {
            agent: "sudokupad-art-143".into(),
            tickets: vec!["143".into()],
            branch: "implement-143".into(),
            workspace: workspace.into(),
            repo: "caneff/sudokupad-art".into(),
            cleanup: "cd /repo && merge-cleanup implement-143 --repo /repo".into(),
            chris_merges: false,
            dispatched_at: "2026-09-21T10:00:00Z".into(),
            proc_start: "1234567".into(),
        }
    }

    /// `implement-dispatch` builds a workspace path itself
    /// (`PathBuf::join`), `merge-cleanup` reads one back from `git worktree
    /// list`, and a symlinked repo root makes the two spellings differ even
    /// though they name the same directory. `canonical_workspace_path` is
    /// the shared normalizer both call sites run through so they converge.
    #[test]
    fn canonical_workspace_path_matches_across_a_symlinked_root() {
        let tmp = TempDir::new().unwrap();
        let real = tmp.path().join("real");
        std::fs::create_dir_all(real.join("wt")).unwrap();
        let link = tmp.path().join("link");
        std::os::unix::fs::symlink(&real, &link).unwrap();

        let via_real = real.join("wt").display().to_string();
        let via_link = link.join("wt").display().to_string();
        assert_ne!(via_real, via_link, "the two spellings must differ for this test to mean anything");
        assert_eq!(canonical_workspace_path(&via_real), canonical_workspace_path(&via_link));
    }

    /// A path that does not exist (already torn down, or never real) is
    /// still usable as a compare key: canonicalization falls back to the
    /// string as given rather than losing the value.
    #[test]
    fn canonical_workspace_path_falls_back_when_the_path_is_gone() {
        assert_eq!(canonical_workspace_path("/no/such/path/at/all"), "/no/such/path/at/all");
    }

    /// The end-to-end case: a record stored under one spelling of a
    /// symlinked workspace is still found and removed when queried under
    /// the other spelling, once both sides canonicalize.
    #[test]
    fn remove_workspace_matches_a_symlinked_spelling_when_canonicalized() {
        let tmp = TempDir::new().unwrap();
        let real = tmp.path().join("real");
        std::fs::create_dir_all(real.join("wt")).unwrap();
        let link = tmp.path().join("link");
        std::os::unix::fs::symlink(&real, &link).unwrap();

        let home = tmp.path();
        let stored = canonical_workspace_path(&link.join("wt").display().to_string());
        append(home, "1", &record(&stored)).unwrap();

        let queried_raw = real.join("wt").display().to_string();
        assert!(remove_workspace(home, &canonical_workspace_path(&queried_raw)));
        assert!(read(home, "1").is_empty());
    }

    #[test]
    fn append_then_read_round_trips() {
        let tmp = TempDir::new().unwrap();
        let home = tmp.path();
        append(home, "123", &record("/repo/.claude/worktrees/implement-143")).unwrap();
        let got = read(home, "123");
        assert_eq!(got, vec![record("/repo/.claude/worktrees/implement-143")]);
    }

    #[test]
    fn a_second_append_adds_a_second_line_rather_than_overwriting() {
        let tmp = TempDir::new().unwrap();
        let home = tmp.path();
        append(home, "123", &record("/repo/.claude/worktrees/implement-143")).unwrap();
        append(home, "123", &record("/repo/.claude/worktrees/implement-200")).unwrap();
        let got = read(home, "123");
        assert_eq!(got.len(), 2);
        assert_eq!(got[0].branch, "implement-143");
        assert_eq!(got[1].workspace, "/repo/.claude/worktrees/implement-200");
    }

    #[test]
    fn read_with_no_file_is_empty_and_a_malformed_line_is_skipped_not_fatal() {
        let tmp = TempDir::new().unwrap();
        let home = tmp.path();
        assert!(read(home, "999").is_empty());

        let path = path_for(home, "123");
        std::fs::create_dir_all(path.parent().unwrap()).unwrap();
        std::fs::write(&path, "not json\n{\"agent\":\"a\",\"tickets\":[\"1\"],\"branch\":\"implement-1\",\"workspace\":\"/w\",\"repo\":\"o/n\",\"cleanup\":\"c\",\"chris_merges\":false,\"dispatched_at\":\"\"}\n")
            .unwrap();
        let got = read(home, "123");
        assert_eq!(got.len(), 1);
        assert_eq!(got[0].agent, "a");
    }

    #[test]
    fn a_record_written_before_proc_start_existed_decodes_with_it_empty() {
        let tmp = TempDir::new().unwrap();
        let home = tmp.path();
        let path = path_for(home, "123");
        std::fs::create_dir_all(path.parent().unwrap()).unwrap();
        std::fs::write(&path, "{\"agent\":\"a\",\"tickets\":[\"1\"],\"branch\":\"implement-1\",\"workspace\":\"/w\",\"repo\":\"o/n\",\"cleanup\":\"c\",\"chris_merges\":false,\"dispatched_at\":\"\"}\n").unwrap();
        let got = read(home, "123");
        assert_eq!(got.len(), 1);
        assert_eq!(got[0].proc_start, "", "a pre-#964-fix record has no proc_start to be stale-checked against");
    }

    #[test]
    fn different_controllers_read_only_their_own_records() {
        let tmp = TempDir::new().unwrap();
        let home = tmp.path();
        append(home, "111", &record("/a")).unwrap();
        append(home, "222", &record("/b")).unwrap();
        assert_eq!(read(home, "111").len(), 1);
        assert_eq!(read(home, "222").len(), 1);
        assert_eq!(read(home, "111")[0].workspace, "/a");
    }

    #[test]
    fn remove_workspace_finds_and_removes_across_controllers() {
        let tmp = TempDir::new().unwrap();
        let home = tmp.path();
        append(home, "111", &record("/a")).unwrap();
        append(home, "111", &record("/b")).unwrap();
        append(home, "222", &record("/c")).unwrap();

        assert!(remove_workspace(home, "/b"));
        let left = read(home, "111");
        assert_eq!(left.len(), 1);
        assert_eq!(left[0].workspace, "/a");
        assert_eq!(read(home, "222").len(), 1, "an unrelated controller's records are untouched");
    }

    #[test]
    fn remove_workspace_with_no_match_is_false_and_leaves_files_untouched() {
        let tmp = TempDir::new().unwrap();
        let home = tmp.path();
        append(home, "111", &record("/a")).unwrap();
        assert!(!remove_workspace(home, "/nope"));
        assert_eq!(read(home, "111").len(), 1);
    }

    #[test]
    fn remove_workspace_with_no_sessions_dir_is_false() {
        let tmp = TempDir::new().unwrap();
        assert!(!remove_workspace(tmp.path(), "/anything"));
    }
}
