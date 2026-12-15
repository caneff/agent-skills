//! A live controller taking over the workers of a dead one: which records
//! are orphaned, and the locked move of one into the adopter's sidecar.

use super::sidecar::{add_line, lock, non_empty_lines, path_for, publish, sidecars};
use super::{WorkerRecord, read};
use std::path::{Path, PathBuf};

/// Test-only failpoint, absent from a release build: a real process death
/// after `adopt` landed the record in the adopter's sidecar and before it
/// removed it from the source, when `LANE_ADOPT_ABORT_AFTER_LANDING` is set.
fn abort_after_landing() {
    #[cfg(debug_assertions)]
    if std::env::var_os("LANE_ADOPT_ABORT_AFTER_LANDING").is_some() {
        std::process::abort();
    }
}

/// Whether the controller that wrote `record` under `pid` is gone: the
/// pid's `/proc` entry does not exist, or it does with a starttime other
/// than the record's — a reused pid, an unrelated session. Anything short of
/// that proof is not orphaned: a record with no `proc_start` under a live
/// pid, a `/proc` entry that exists but cannot be read, a sidecar named by no
/// pid at all. Two controllers for one worker is the failure adoption must
/// never cause, so an absent answer never reads as dead.
fn is_orphaned(pid: &str, record: &WorkerRecord) -> bool {
    let Some(pid) = pid.parse::<i32>().ok().filter(|p| *p > 0) else { return false };
    match std::fs::metadata(format!("/proc/{pid}")) {
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => true,
        Err(_) => false,
        Ok(_) => crate::proc_info::read_stat(pid).is_some_and(|stat| !record.proc_start.is_empty() && stat.start != record.proc_start),
    }
}

/// Every record whose controller is gone and whose workspace still exists,
/// as (the dead controller's pid, record) — what a live session may adopt.
/// A workspace already torn down has nothing left to adopt, and a worker a
/// live controller holds is no orphan whatever stale copies say: adoption
/// lands the record before removing the dead copy, so a crash between the
/// two leaves both.
pub fn orphans(home: &Path) -> Vec<(String, WorkerRecord)> {
    let all: Vec<(String, WorkerRecord)> =
        sidecars(home).into_iter().flat_map(|(pid, _)| read(home, &pid).into_iter().map(move |r| (pid.clone(), r))).collect();
    let held = |r: &WorkerRecord| all.iter().any(|(pid, h)| h.agent == r.agent && h.workspace == r.workspace && !is_orphaned(pid, h));
    all.iter().filter(|(pid, r)| is_orphaned(pid, r) && !held(r) && Path::new(&r.workspace).is_dir()).cloned().collect()
}

/// The one lock every adoption holds from its scan to its landing.
fn adopt_lock_path(home: &Path) -> PathBuf {
    home.join(".claude/sessions/.adopt.lock")
}

#[derive(Debug, PartialEq)]
pub enum AdoptRefusal {
    /// No record under the given tree names the agent — or another session
    /// took it between this call's scan and its lock.
    NotFound,
    /// The record's controller, at this pid, is alive.
    ControllerAlive(String),
    /// The record's workspace, this path, no longer exists.
    TornDown(String),
    /// A sidecar could not be opened, locked, read or written.
    Io(String),
}

/// A record `adopt` moved: the dead controller's pid it came from, the
/// record as the adopter's sidecar now holds it, and whether the dead copy
/// could not be removed after the landing — inert, since a live controller
/// holds the worker, and cleared with the workspace by `merge-cleanup`.
#[derive(Debug)]
pub struct Adopted {
    pub from_pid: String,
    pub record: WorkerRecord,
    pub stale_copy_left: bool,
}

/// The session taking a worker over: its pid, which names its sidecar, and
/// its `/proc/<pid>/stat` starttime, which the moved record is restamped
/// with. The two identify one process only together.
#[derive(Debug, Clone, Copy)]
pub struct Adopter<'a> {
    pub pid: &'a str,
    pub start: &'a str,
}

/// Makes the session `me` the controller of the worker `agent` whose
/// workspace sits under `within`: moves its record out of its dead
/// controller's sidecar into `me.pid`'s, restamped with `me.start` so
/// `controller-restore` restores it here after a `/clear`. Refuses while
/// the record's controller is alive — two controllers for one worker is the
/// failure this exists to prevent — and when the workspace is gone.
///
/// Every adoption holds one lock, `.adopt.lock` beside the sidecars, from
/// its scan for a live holder to its landing, so two sessions adopting one
/// worker serialize: the second finds the first's copy alive and is
/// refused. The move itself also takes the exclusive lock `append` and
/// `remove_workspace` take, on both sidecars, in path order, and publishes
/// each sidecar whole (`publish`), so a death mid-write never leaves either
/// one short of a record it held. The record lands in the adopter's sidecar
/// before it leaves the dead one: a process death between the two leaves a
/// duplicate the live copy outranks — `orphans` never offers it, and this
/// refuses it — never a worker in neither file.
pub fn adopt(home: &Path, agent: &str, within: &str, me: Adopter) -> Result<Adopted, AdoptRefusal> {
    let io = |e: std::io::Error| AdoptRefusal::Io(e.to_string());
    std::fs::create_dir_all(home.join(".claude/sessions")).map_err(io)?;
    let guard = std::fs::OpenOptions::new().create(true).truncate(false).write(true).open(adopt_lock_path(home)).map_err(io)?;
    guard.lock().map_err(io)?;
    let names = |r: &WorkerRecord| r.agent == agent && crate::sessions::in_tree(&r.workspace, within);
    let candidates: Vec<(String, PathBuf, Vec<WorkerRecord>)> = sidecars(home)
        .into_iter()
        .map(|(pid, path)| {
            let named: Vec<WorkerRecord> = read(home, &pid).into_iter().filter(|r| names(r)).collect();
            (pid, path, named)
        })
        .filter(|(_, _, named)| !named.is_empty())
        .collect();
    // Any live holder refuses outright, before anything is locked: the
    // worker already has a controller, whatever other copies say.
    for (pid, _, named) in &candidates {
        if named.iter().any(|r| !is_orphaned(pid, r)) {
            return Err(AdoptRefusal::ControllerAlive(pid.clone()));
        }
    }
    for (pid, path, _) in &candidates {
        if let Some(adopted) = move_record(home, pid, path, &names, me)? {
            return Ok(adopted);
        }
    }
    Err(AdoptRefusal::NotFound)
}

/// `adopt`'s locked step for one source sidecar. `Ok(None)`: the record was
/// no longer there once the lock was held. Lands the record in the adopter's
/// sidecar first, then removes it from the source.
fn move_record(
    home: &Path,
    from_pid: &str,
    from: &Path,
    names: &dyn Fn(&WorkerRecord) -> bool,
    me: Adopter,
) -> Result<Option<Adopted>, AdoptRefusal> {
    let io = |e: std::io::Error| AdoptRefusal::Io(e.to_string());
    let own = path_for(home, me.pid);
    let mut paths = vec![own.as_path(), from];
    paths.sort();
    paths.dedup();
    let _guards = paths.into_iter().map(lock).collect::<std::io::Result<Vec<_>>>().map_err(io)?;

    let raw = std::fs::read_to_string(from).map_err(io)?;
    let lines = non_empty_lines(&raw);
    let Some((at, record)) =
        lines.iter().enumerate().find_map(|(i, l)| serde_json::from_str::<WorkerRecord>(l).ok().filter(|r| names(r)).map(|r| (i, r)))
    else {
        return Ok(None);
    };
    if !is_orphaned(from_pid, &record) {
        return Err(AdoptRefusal::ControllerAlive(from_pid.to_string()));
    }
    if !Path::new(&record.workspace).is_dir() {
        return Err(AdoptRefusal::TornDown(record.workspace));
    }

    let adopted = WorkerRecord { proc_start: me.start.to_string(), ..record };
    let line = serde_json::to_string(&adopted).map_err(|e| AdoptRefusal::Io(e.to_string()))?;
    let mut kept: Vec<&str> = lines.iter().enumerate().filter(|(i, _)| *i != at).map(|(_, l)| *l).collect();
    let stale_copy_left = if own == from {
        kept.push(&line);
        publish(from, &kept).map_err(io)?;
        false
    } else {
        // Landing first: a failed publish leaves the source untouched,
        // and a death after it leaves a duplicate the live copy outranks
        // rather than a worker in neither file.
        add_line(&own, &line).map_err(io)?;
        abort_after_landing();
        publish(from, &kept).is_err()
    };
    Ok(Some(Adopted { from_pid: from_pid.to_string(), record: adopted, stale_copy_left }))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::workers::append;
    use crate::workers::sidecar::sibling;
    use crate::workers::sidecar::tests::hold_lock;
    use crate::workers::tests::record;
    use tempfile::TempDir;

    /// `adopt`'s check-and-move holds the source sidecar's lock, so a
    /// second adopter cannot read the record between the first's check and
    /// its rewrite. Holds that lock externally and proves the move cannot
    /// finish while it is held — called on `move_record` directly, since
    /// `adopt`'s own pre-scan `read` would block on the shared lock first
    /// and pass this whether or not the move locks. Then releases it: the
    /// move lands, and a second adopter finds the worker controlled by a
    /// live session.
    #[test]
    fn adopt_moves_under_the_source_lock_and_a_second_adopter_is_refused() {
        let tmp = TempDir::new().unwrap();
        let home = tmp.path().to_path_buf();
        let ws = tmp.path().join("repo/.claude/worktrees/implement-143");
        std::fs::create_dir_all(&ws).unwrap();
        let ws = ws.display().to_string();
        let dead = i32::MAX.to_string();
        append(&home, &dead, &record(&ws)).unwrap();
        let me = std::process::id().to_string();
        let my_start = crate::proc_info::read_stat(std::process::id() as i32).unwrap().start;

        let held = hold_lock(&home, &dead);
        let (done_tx, done_rx) = std::sync::mpsc::channel();
        let (h, root, me2, start2) = (home.clone(), tmp.path().display().to_string(), me.clone(), my_start.clone());
        let adopter = std::thread::spawn(move || {
            let names = |r: &WorkerRecord| r.agent == "sudokupad-art-143" && crate::sessions::in_tree(&r.workspace, &root);
            let got = move_record(&h, &i32::MAX.to_string(), &path_for(&h, &i32::MAX.to_string()), &names, Adopter { pid: &me2, start: &start2 });
            let _ = done_tx.send(());
            got
        });
        assert!(done_rx.recv_timeout(std::time::Duration::from_millis(300)).is_err(), "adopt ran without the lock");
        drop(held);
        let adopted = adopter.join().unwrap().unwrap().expect("the record was there to move");
        assert_eq!(adopted.from_pid, dead);
        assert!(read(&home, &dead).is_empty());
        assert_eq!(read(&home, &me), vec![WorkerRecord { proc_start: my_start.clone(), ..record(&ws) }]);

        let root = tmp.path().display().to_string();
        assert_eq!(adopt(&home, "sudokupad-art-143", &root, Adopter { pid: "1", start: "1" }).unwrap_err(), AdoptRefusal::ControllerAlive(me));
    }

    /// Only a pid that verifiably does not exist is a dead controller. A
    /// sidecar whose name is no pid proves nothing about its controller,
    /// and reading it as dead would hand its worker a second one.
    #[test]
    fn only_a_pid_that_does_not_exist_is_a_dead_controller() {
        let r = record("/w");
        assert!(is_orphaned(&i32::MAX.to_string(), &r), "no such process");
        assert!(!is_orphaned("not-a-pid", &r), "a name that is no pid proves nothing");
        assert!(!is_orphaned("0", &r), "pid 0 is no controller's");
    }

    /// A failed landing must leave the record where it was — a worker in
    /// neither file is one nothing will ever offer or restore again. A
    /// directory squats on the adopter's `<sidecar>.tmp` here, so the
    /// landing's publish cannot create its temp file and fails.
    #[test]
    fn a_failed_write_into_the_adopters_sidecar_leaves_the_record_where_it_was() {
        let tmp = TempDir::new().unwrap();
        let home = tmp.path();
        let ws = tmp.path().join("repo/.claude/worktrees/implement-143");
        std::fs::create_dir_all(&ws).unwrap();
        let ws = ws.display().to_string();
        let dead = i32::MAX.to_string();
        append(home, &dead, &record(&ws)).unwrap();
        std::fs::create_dir(sibling(&path_for(home, "4242"), "tmp")).unwrap();

        let root = tmp.path().display().to_string();
        let names = |r: &WorkerRecord| r.agent == "sudokupad-art-143" && crate::sessions::in_tree(&r.workspace, &root);
        let got = move_record(home, &dead, &path_for(home, &dead), &names, Adopter { pid: "4242", start: "1" });
        assert!(matches!(got, Err(AdoptRefusal::Io(_))), "{got:?}");
        assert_eq!(read(home, &dead), vec![record(&ws)], "the record is back where it was");
    }

    /// The move re-checks, under the lock, that the controller is still
    /// gone — `adopt`'s pre-scan ran unlocked, and a record can come alive
    /// in between (another session adopting it). Called on `move_record`
    /// directly so the pre-scan cannot answer first.
    #[test]
    fn the_move_refuses_a_record_whose_controller_is_alive_under_the_lock() {
        let tmp = TempDir::new().unwrap();
        let home = tmp.path();
        let ws = tmp.path().join("repo/.claude/worktrees/implement-143");
        std::fs::create_dir_all(&ws).unwrap();
        let ws = ws.display().to_string();
        let me = std::process::id().to_string();
        let my_start = crate::proc_info::read_stat(std::process::id() as i32).unwrap().start;
        let live = WorkerRecord { proc_start: my_start, ..record(&ws) };
        append(home, &me, &live).unwrap();

        let names = |r: &WorkerRecord| r.agent == "sudokupad-art-143";
        let got = move_record(home, &me, &path_for(home, &me), &names, Adopter { pid: "4242", start: "1" });
        assert_eq!(got.unwrap_err(), AdoptRefusal::ControllerAlive(me.clone()));
        assert_eq!(read(home, &me), vec![live]);
        assert!(read(home, "4242").is_empty());
    }

    /// The move holds the adopter's own sidecar lock too, so a `/clear`'s
    /// restore read or a concurrent dispatch append on the adopter never
    /// interleaves with the landing. Holds that lock externally and proves
    /// the move cannot finish while it is held.
    #[test]
    fn the_move_waits_for_the_adopters_own_sidecar_lock() {
        let tmp = TempDir::new().unwrap();
        let home = tmp.path().to_path_buf();
        let ws = tmp.path().join("repo/.claude/worktrees/implement-143");
        std::fs::create_dir_all(&ws).unwrap();
        let ws = ws.display().to_string();
        let dead = i32::MAX.to_string();
        append(&home, &dead, &record(&ws)).unwrap();
        append(&home, "4242", &record("/other")).unwrap();

        let held = hold_lock(&home, "4242");
        let (done_tx, done_rx) = std::sync::mpsc::channel();
        let h = home.clone();
        let mover = std::thread::spawn(move || {
            let names = |r: &WorkerRecord| r.agent == "sudokupad-art-143" && r.workspace != "/other";
            let got = move_record(&h, &i32::MAX.to_string(), &path_for(&h, &i32::MAX.to_string()), &names, Adopter { pid: "4242", start: "1" });
            let _ = done_tx.send(());
            got
        });
        assert!(done_rx.recv_timeout(std::time::Duration::from_millis(300)).is_err(), "the move ran without the adopter's lock");
        drop(held);
        assert!(mover.join().unwrap().unwrap().is_some());
        assert_eq!(read(&home, "4242").len(), 2);
    }

    /// A move within one sidecar (a reused pid) still holds its lock.
    #[test]
    fn a_move_within_one_sidecar_waits_for_its_lock() {
        let tmp = TempDir::new().unwrap();
        let (home, dead) = (tmp.path().to_path_buf(), i32::MAX.to_string());
        append(&home, &dead, &record(&home.display().to_string())).unwrap();
        let held = hold_lock(&home, &dead);
        let (done_tx, done_rx) = std::sync::mpsc::channel();
        let (h, d) = (home.clone(), dead.clone());
        let mover = std::thread::spawn(move || {
            let got = move_record(&h, &d, &path_for(&h, &d), &|_: &WorkerRecord| true, Adopter { pid: &d, start: "1" }).map(|a| a.is_some());
            let _ = done_tx.send(());
            got
        });
        assert!(done_rx.recv_timeout(std::time::Duration::from_millis(300)).is_err(), "the move ran without the lock");
        drop(held);
        assert_eq!(mover.join().unwrap(), Ok(true));
    }

    /// Every adoption runs under one lock, so the scan for a live holder
    /// and the landing are one step across all sidecars — two adopters
    /// taking the two stale copies a crash can leave would otherwise each
    /// find its own copy orphaned and both win. Holds that lock externally
    /// and proves `adopt` cannot finish while it is held.
    #[test]
    fn every_adoption_waits_for_the_one_adoption_lock() {
        let tmp = TempDir::new().unwrap();
        let home = tmp.path().to_path_buf();
        let ws = tmp.path().join("repo/.claude/worktrees/implement-143");
        std::fs::create_dir_all(&ws).unwrap();
        let ws = ws.display().to_string();
        append(&home, &i32::MAX.to_string(), &record(&ws)).unwrap();

        let held = std::fs::OpenOptions::new().create(true).truncate(false).write(true).open(adopt_lock_path(&home)).unwrap();
        held.lock().unwrap();
        let (done_tx, done_rx) = std::sync::mpsc::channel();
        let (h, root) = (home.clone(), tmp.path().display().to_string());
        let adopter = std::thread::spawn(move || {
            let got = adopt(&h, "sudokupad-art-143", &root, Adopter { pid: "4242", start: "1" });
            let _ = done_tx.send(());
            got
        });
        assert!(done_rx.recv_timeout(std::time::Duration::from_millis(300)).is_err(), "adopt ran without the adoption lock");
        drop(held);
        assert!(adopter.join().unwrap().is_ok());
    }
}
