
use std::env;

/// `GH_VIEW_BARRIER_DIR`: holds each dispatch (keyed by parent pid) at its
/// second view of a ticket, the reread before its claim edit, until two
/// dispatches reach theirs or 3s pass. Holding the first view instead would
/// leave both unsynchronized up to the reread, and the race test would depend
/// on timing.
pub(crate) fn view_barrier(n: &str) {
    let Ok(dir) = env::var("GH_VIEW_BARRIER_DIR") else { return };
    let ppid = std::fs::read_to_string("/proc/self/stat")
        .ok()
        .and_then(|s| s.rsplit_once(')').and_then(|(_, r)| r.split_whitespace().nth(1).map(str::to_string)))
        .unwrap_or_default();
    // Keyed per (pid, ticket): a clump reads several tickets in one process,
    // and a pid-only marker would let one ticket's reread satisfy another's
    // wait.
    let count_file = std::path::Path::new(&dir).join(format!("{ppid}.{n}.views"));
    // Panic, never swallow: a dropped write or garbage count read as "first
    // view" would open the barrier, and the race test would pass
    // unsynchronized.
    let seen = match std::fs::read_to_string(&count_file) {
        Ok(s) if s.is_empty() => 1,
        Ok(s) => s.trim().parse::<u32>().unwrap_or_else(|e| panic!("GH_VIEW_BARRIER_DIR: {count_file:?} held {s:?}, not a count: {e}")) + 1,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => 1,
        Err(e) => panic!("GH_VIEW_BARRIER_DIR: could not read {count_file:?}: {e}"),
    };
    std::fs::write(&count_file, seen.to_string()).unwrap_or_else(|e| panic!("GH_VIEW_BARRIER_DIR: could not write {count_file:?}: {e}"));
    if seen != 2 {
        return;
    }
    let mine = std::path::Path::new(&dir).join(format!("{ppid}.{n}.reread"));
    std::fs::write(&mine, "").unwrap_or_else(|e| panic!("GH_VIEW_BARRIER_DIR: could not write {mine:?}: {e}"));
    // Busy-spin ~50ms so both dispatches release within microseconds: a coarse
    // poll lets the first finish its edit before the second rereads. Then
    // sleep, so a lock-held run does not peg a core for the 3s deadline.
    let suffix = format!(".{n}.reread");
    let is_reread_marker = |e: &std::fs::DirEntry| e.file_name().to_string_lossy().ends_with(&suffix);
    let count = || {
        std::fs::read_dir(&dir)
            .unwrap_or_else(|e| panic!("GH_VIEW_BARRIER_DIR: could not read_dir {dir:?}: {e}"))
            .map(|entry| entry.unwrap_or_else(|e| panic!("GH_VIEW_BARRIER_DIR: could not read an entry of {dir:?}: {e}")))
            .filter(is_reread_marker)
            .count()
    };
    let spin_until = std::time::Instant::now() + std::time::Duration::from_millis(50);
    while count() < 2 && std::time::Instant::now() < spin_until {
        std::hint::spin_loop();
    }
    let deadline = std::time::Instant::now() + std::time::Duration::from_secs(3);
    while count() < 2 && std::time::Instant::now() < deadline {
        std::thread::sleep(std::time::Duration::from_micros(200));
    }
}
