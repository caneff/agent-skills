//! The worker-record file beside a controller's session record: its name,
//! its lock, and the whole-file replacement every writer publishes through.

use std::io::Write;
use std::path::{Path, PathBuf};

/// The sibling file beside `<home>/.claude/sessions/<pid>.json` this
/// controller's dispatched workers are recorded in.
pub(super) fn path_for(home: &Path, pid: &str) -> PathBuf {
    home.join(".claude/sessions").join(format!("{pid}.workers.jsonl"))
}

/// Publishes the locked sidecar at `path` with `line` added after its
/// existing records. The caller holds `lock`.
pub(super) fn add_line(path: &Path, line: &str) -> std::io::Result<()> {
    let raw = read_if_present(path)?;
    let mut lines = non_empty_lines(&raw);
    lines.push(line);
    publish(path, &lines)
}

/// The lock file beside a sidecar, `<pid>.workers.jsonl.lock`. The lock
/// lives here rather than on the sidecar's own handle because `publish`
/// swaps the sidecar's inode by rename: a lock on the old inode would not
/// exclude a writer that opens the new one. This file is never replaced or
/// removed, so every holder locks the same inode.
pub(super) fn lock_path(sidecar: &Path) -> PathBuf {
    sibling(sidecar, "lock")
}

/// `sidecar`'s file name with `.<suffix>` added after the whole of it.
pub(super) fn sibling(sidecar: &Path, suffix: &str) -> PathBuf {
    let mut name = sidecar.file_name().unwrap_or_default().to_os_string();
    name.push(".");
    name.push(suffix);
    sidecar.with_file_name(name)
}

pub(super) fn open_lock(sidecar: &Path) -> std::io::Result<std::fs::File> {
    std::fs::OpenOptions::new().create(true).truncate(false).write(true).open(lock_path(sidecar))
}

/// The sidecar's exclusive lock, held until the returned handle drops. Every
/// writer — `append`, `remove_workspace` and adoption's move — holds it
/// across its whole read-modify-publish, so no write lands between another's
/// read and its publish and is lost to it.
pub(super) fn lock(sidecar: &Path) -> std::io::Result<std::fs::File> {
    let f = open_lock(sidecar)?;
    f.lock()?;
    Ok(f)
}

pub(super) fn read_if_present(path: &Path) -> std::io::Result<String> {
    match std::fs::read_to_string(path) {
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(String::new()),
        other => other,
    }
}

pub(super) fn non_empty_lines(raw: &str) -> Vec<&str> {
    raw.lines().filter(|l| !l.trim().is_empty()).collect()
}

/// Replaces the whole of a locked sidecar with `lines`, one record each, so
/// that a death, kill or full disk at any point leaves either the old file or
/// the new one, never a truncated one: the new contents go to
/// `<sidecar>.tmp` and replace the sidecar through `atomic::replace`. The caller
/// holds `lock`, which is what makes one fixed temp name safe; a temp file a
/// crash left behind is truncated by the next publish.
pub(super) fn publish(path: &Path, lines: &[&str]) -> std::io::Result<()> {
    let mut out = lines.join("\n");
    if !out.is_empty() {
        out.push('\n');
    }
    crate::atomic::replace(path, &sibling(path, "tmp"), out.as_bytes(), None, |f| abort_mid_write(path, f, out.as_bytes()))
}

/// Test-only failpoint, absent from a release build: a process death partway
/// through publishing the sidecar `LANE_SIDECAR_ABORT_MID_WRITE` names, after
/// the first half of its new contents reached `f`.
pub(super) fn abort_mid_write(path: &Path, f: &mut std::fs::File, bytes: &[u8]) {
    #[cfg(debug_assertions)]
    if std::env::var_os("LANE_SIDECAR_ABORT_MID_WRITE").is_some_and(|name| path.file_name() == Some(name.as_os_str())) {
        let _ = f.write_all(&bytes[..bytes.len() / 2]);
        std::process::abort();
    }
    #[cfg(not(debug_assertions))]
    let _ = (path, f, bytes);
}

/// Every `<pid>.workers.jsonl` under `<home>/.claude/sessions`, as
/// (pid, path), in path order.
pub(super) fn sidecars(home: &Path) -> Vec<(String, PathBuf)> {
    let Ok(entries) = std::fs::read_dir(home.join(".claude/sessions")) else { return Vec::new() };
    let mut out: Vec<(String, PathBuf)> = entries
        .filter_map(Result::ok)
        .filter_map(|e| {
            let name = e.file_name().to_str()?.strip_suffix(".workers.jsonl")?.to_string();
            Some((name, e.path()))
        })
        .collect();
    out.sort_by(|a, b| a.1.cmp(&b.1));
    out
}

#[cfg(test)]
pub(super) mod tests {
    use super::*;
    use crate::workers::tests::record;
    use crate::workers::{append, read, remove_workspace};
    use std::io::{Seek, SeekFrom};
    use tempfile::TempDir;

    /// Holds the lock every sidecar writer takes, as a racing writer would.
    pub(in crate::workers) fn hold_lock(home: &Path, pid: &str) -> std::fs::File {
        lock(&path_for(home, pid)).unwrap()
    }

    /// `read` takes the lock every writer holds (shared is enough), so a
    /// read landing while a writer holds it blocks until the write is done
    /// rather than observing the file mid-write and returning no records —
    /// the torn read `controller-restore` would otherwise hit. Holds the
    /// lock across an in-place truncate, as a writer that did not publish
    /// by rename would, spawns `read` on another thread, proves it cannot
    /// return while the lock is held, then completes the write and checks
    /// `read` observes the full content rather than the empty truncated
    /// file.
    #[test]
    fn read_waits_for_the_lock_so_it_never_observes_a_torn_truncate() {
        let tmp = TempDir::new().unwrap();
        let home = tmp.path().to_path_buf();
        append(&home, "111", &record("/a")).unwrap();
        append(&home, "111", &record("/b")).unwrap();

        let path = path_for(&home, "111");
        let lock = hold_lock(&home, "111");
        let mut held = std::fs::OpenOptions::new().read(true).write(true).open(&path).unwrap();
        held.set_len(0).unwrap();
        held.seek(SeekFrom::Start(0)).unwrap();

        let (read_done_tx, read_done_rx) = std::sync::mpsc::channel();
        let h = home.clone();
        let reader = std::thread::spawn(move || {
            let got = read(&h, "111");
            let _ = read_done_tx.send(());
            got
        });

        // Proof read goes through the lock: it must not return while this
        // test holds it, even though the file on disk is empty right now.
        assert!(read_done_rx.recv_timeout(std::time::Duration::from_millis(300)).is_err(), "read ran without the lock");

        let mut line_a = serde_json::to_string(&record("/a")).unwrap();
        line_a.push('\n');
        let mut line_b = serde_json::to_string(&record("/b")).unwrap();
        line_b.push('\n');
        held.set_len(0).unwrap();
        held.seek(SeekFrom::Start(0)).unwrap();
        held.write_all(line_a.as_bytes()).unwrap();
        held.write_all(line_b.as_bytes()).unwrap();
        drop(lock);

        let got = reader.join().unwrap();
        let workspaces: Vec<&str> = got.iter().map(|r| r.workspace.as_str()).collect();
        assert_eq!(workspaces, vec!["/a", "/b"], "read must observe the completed rewrite, not the torn truncate");
    }

    /// The lock survives a publish's rename; one on the sidecar's own inode
    /// would not.
    #[test]
    fn the_lock_still_excludes_a_writer_after_a_publish_renames_the_sidecar() {
        let tmp = TempDir::new().unwrap();
        let home = tmp.path().to_path_buf();
        append(&home, "111", &record("/a")).unwrap();
        let held = hold_lock(&home, "111");
        publish(&path_for(&home, "111"), &[]).unwrap();
        let (done_tx, done_rx) = std::sync::mpsc::channel();
        let h = home.clone();
        let appender = std::thread::spawn(move || {
            append(&h, "111", &record("/b")).unwrap();
            let _ = done_tx.send(());
        });
        assert!(done_rx.recv_timeout(std::time::Duration::from_millis(300)).is_err(), "append ran without the lock after the rename");
        drop(held);
        appender.join().unwrap();
    }

    /// `remove_workspace`'s read/filter/write and `append`'s write must
    /// serialize on the same file lock, or an append landing between the
    /// read and the write is silently lost. Holds an exclusive lock
    /// externally, proves neither call can finish while it is held — that
    /// is what makes the earlier version of both unlocked — then releases
    /// it and checks the racing append survived the rewrite.
    #[test]
    fn append_and_remove_serialize_on_the_file_lock_so_a_racing_append_is_never_lost() {
        let tmp = TempDir::new().unwrap();
        let home = tmp.path().to_path_buf();
        append(&home, "111", &record("/a")).unwrap();
        append(&home, "111", &record("/b")).unwrap();

        let held = hold_lock(&home, "111");

        let (remove_done_tx, remove_done_rx) = std::sync::mpsc::channel();
        let h1 = home.clone();
        let remover = std::thread::spawn(move || {
            let removed = remove_workspace(&h1, "/b");
            let _ = remove_done_tx.send(());
            removed
        });

        let (append_done_tx, append_done_rx) = std::sync::mpsc::channel();
        let h2 = home.clone();
        let appender = std::thread::spawn(move || {
            append(&h2, "111", &record("/c")).unwrap();
            let _ = append_done_tx.send(());
        });

        // Neither can finish while this test holds the lock — proof both
        // the rewrite and the append go through it, not just one of them.
        assert!(remove_done_rx.recv_timeout(std::time::Duration::from_millis(300)).is_err(), "remove_workspace ran without the lock");
        assert!(append_done_rx.recv_timeout(std::time::Duration::from_millis(50)).is_err(), "append ran without the lock");

        drop(held);
        assert!(remover.join().unwrap());
        appender.join().unwrap();

        let left = read(&home, "111");
        let workspaces: Vec<&str> = left.iter().map(|r| r.workspace.as_str()).collect();
        assert!(workspaces.contains(&"/a"), "{workspaces:?}");
        assert!(workspaces.contains(&"/c"), "a racing append must survive a concurrent remove: {workspaces:?}");
        assert!(!workspaces.contains(&"/b"), "{workspaces:?}");
    }
}
