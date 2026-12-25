
use crate::runner::quiet_stdout;
use crate::worktree::Worktrees;
use std::path::Path;

mod entry;
use entry::{IgnoredEntry, declared_discardable, is_cache, is_declared, unquote};
pub use entry::CACHE_DIRS;
mod names;
pub use names::{DirtyKind, NAMES_SHOWN, collapse_nested_worktrees, first_names, names_shown};

/// What `git worktree remove --force` would throw away: a worktree's `git
/// status --porcelain --ignored` entries, by kind. Git collapses an ignored
/// directory to one entry; `file_ignored` expands it by what is on disk
/// beneath.
#[derive(Default)]
pub struct WorktreeFiles {
    pub modified: Vec<String>,
    pub untracked: Vec<String>,
    /// Ignored entries that are not caches, plus a nested worktree's modified,
    /// untracked and ignored files, prefixed by its path.
    pub ignored: Vec<String>,
    pub caches: Vec<String>,
    /// Ignored directory paths, no trailing slash, holding no file beneath
    /// them: the removal loses nothing, so they are not work.
    pub empty_dirs: Vec<String>,
    /// Ignored entries the repo's AGENTS.md declares discardable; apart from
    /// `caches` so the output says who approved the loss.
    pub declared: Vec<String>,
    /// Ignored entries under `.scratch/` that `drop_scratch` took out of
    /// `ignored`, for the caller to name once the removal has happened.
    pub scratch: Vec<String>,
    /// Ignored files `--keep-e2e-artifacts` will move out of the worktree,
    /// taken out of `ignored`: approved, so `since` never reports one as new.
    pub kept: Vec<String>,
    /// Registered linked worktrees nested anywhere beneath this one, outer
    /// before inner. Their own uncommitted work is in `ignored`, prefixed.
    pub nested: Vec<NestedWorktree>,
}

pub struct NestedWorktree {
    pub path: String,
    /// The git directory of the repo it is registered with, which may not be
    /// the parent's: `git worktree remove` has to run against that one.
    pub common_dir: String,
    /// That repo's primary checkout, whose AGENTS.md says what in this
    /// worktree is discardable.
    primary: String,
}

/// Whether an `ignored` entry sits under the workspace's `.scratch/`.
pub fn is_scratch(name: &str) -> bool {
    name == ".scratch/" || name.starts_with(".scratch/")
}

/// A linked worktree registered with some repo: its `.git` is a file and git
/// can name that repo's git directory. A made-up `.git` file, or a full clone,
/// is not.
fn nested_worktree(dir: &Path) -> Option<NestedWorktree> {
    if !dir.join(".git").is_file() {
        return None;
    }
    let path = dir.to_str()?;
    let common_dir = quiet_stdout("git", &["-C", path, "rev-parse", "--path-format=absolute", "--git-common-dir"])?;
    // Registered with that repo: a byte copy of a worktree keeps a `.git`
    // pointer that resolves, but is listed nowhere, and `worktree remove`
    // refuses it.
    let here = dir.canonicalize().ok()?;
    let listed = Worktrees::parse(&quiet_stdout("git", &["--git-dir", &common_dir, "worktree", "list", "--porcelain"])?)?;
    let registered = listed.all().iter().any(|w| Path::new(&w.path).canonicalize().is_ok_and(|p| p == here));
    registered.then(|| NestedWorktree { path: path.to_string(), common_dir, primary: listed.primary().to_string() })
}

impl WorktreeFiles {
    /// `None` when git cannot read the status of a worktree that is on disk;
    /// one whose directory is gone holds nothing to lose. The modes are
    /// spelled out so a `status.showUntrackedFiles=no` config cannot hide
    /// files from the guard: untracked files one by one, so `recheck` sees a
    /// file new inside `dir/`; `matching`, not `traditional`, so a directory
    /// holding only an ignored cache is not collapsed to its parent, which
    /// `is_cache` could not tell from work. `primary` is the primary checkout
    /// of `wt`'s repo: its AGENTS.md says which ignored names are discardable.
    pub fn read(wt: &str, primary: &str) -> Option<Self> {
        let Some(out) = quiet_stdout("git", &["-C", wt, "status", "--porcelain", "--untracked-files=all", "--ignored=matching"]) else {
            return (!Path::new(wt).exists()).then(Self::default);
        };
        let declared_names = declared_discardable(primary);
        let mut files = Self::default();
        for line in out.lines().filter(|l| l.len() > 3) {
            let (code, rest) = (&line[..2], &line[3..]);
            if code == "??" {
                let entry = IgnoredEntry::parse(rest);
                if entry.is_dir && files.take_nested(wt, &Path::new(wt).join(&entry.path)) {
                    continue;
                }
            }
            if code == "!!" {
                files.file_ignored(wt, &declared_names, IgnoredEntry::parse(rest));
                continue;
            }
            // Porcelain v1 writes a rename or copy as `<orig> -> <new>`, each
            // path quoted on its own: unquoting the line whole strands the
            // inner quotes. Only for R and C: in any other entry ` -> ` is
            // part of a filename.
            let name = match code.as_bytes()[0] {
                b'R' | b'C' => rest
                    .split_once(" -> ")
                    .map_or_else(|| unquote(rest), |(from, to)| format!("{} -> {}", unquote(from), unquote(to))),
                _ => unquote(rest),
            };
            match code {
                "??" => files.untracked.push(name),
                _ => files.modified.push(name),
            }
        }
        Some(files)
    }

    /// Files one ignored entry as cache, declared-discardable, a nested
    /// worktree, work or empty. `--ignored=matching` gives a directory one
    /// line whether it holds nothing or hundreds of files, so classify by
    /// contents: no file is `empty`, not work; any file lands in `ignored`
    /// under its real name, so the refusal states the true count. A
    /// non-directory entry, and a directory the walk cannot read, stay
    /// `ignored` as themselves: unreadable fails closed.
    fn file_ignored(&mut self, wt: &str, declared_names: &[String], entry: IgnoredEntry) {
        if is_cache(wt, &entry) {
            self.caches.push(entry.shown());
        } else if is_declared(declared_names, &entry) {
            // Discarded unasked, but a registered worktree beneath it is
            // found first, so it is removed properly and its uncommitted
            // work is not discarded by a declaration about build output.
            if entry.is_dir {
                self.find_nested(wt, &Path::new(wt).join(&entry.path));
            }
            self.declared.push(entry.shown());
        } else if !entry.is_dir {
            self.ignored.push(entry.shown());
        } else if !self.take_nested(wt, &Path::new(wt).join(&entry.path)) {
            match files_under(&Path::new(wt).join(&entry.path), &mut |d| self.take_nested(wt, d)) {
                Some(f) if f.is_empty() => self.empty_dirs.push(entry.path),
                Some(f) => self.ignored.extend(f.into_iter().map(|rel| format!("{}/{rel}", entry.path))),
                None => self.ignored.push(entry.shown()),
            }
        }
    }

    /// When `dir` is the root of a registered linked worktree, files it under
    /// `nested`, puts its uncommitted work into `ignored` under its path from
    /// `wt`, and returns true so the walk skips it. Its checkout is not work;
    /// what git does not hold in it is.
    fn take_nested(&mut self, wt: &str, dir: &Path) -> bool {
        let Some(nested) = nested_worktree(dir) else { return false };
        let prefix = dir.strip_prefix(wt).unwrap_or(dir).display().to_string();
        let inner = Self::read(&nested.path, &nested.primary);
        self.nested.push(nested);
        match inner {
            // Unreadable: not known clean, so it refuses under its own name.
            None => self.ignored.push(format!("{prefix}/")),
            Some(inner) => {
                let held = inner.modified.iter().chain(&inner.untracked).chain(&inner.ignored);
                self.ignored.extend(held.map(|f| format!("{prefix}/{f}")));
                self.caches.extend(inner.caches.iter().map(|f| format!("{prefix}/{f}")));
                self.declared.extend(inner.declared.iter().map(|f| format!("{prefix}/{f}")));
                self.nested.extend(inner.nested);
            }
        }
        true
    }

    fn find_nested(&mut self, wt: &str, dir: &Path) {
        let mut stack = vec![dir.to_path_buf()];
        while let Some(d) = stack.pop() {
            if self.take_nested(wt, &d) {
                continue;
            }
            let Ok(entries) = std::fs::read_dir(&d) else { continue };
            stack.extend(entries.flatten().filter(|e| e.file_type().is_ok_and(|t| t.is_dir())).map(|e| e.path()));
        }
    }

    /// Modified, untracked or non-cache ignored files: work a removal would
    /// lose. Caches are not — every worktree holds `.venv/` or `target/`
    /// after a merge.
    pub fn is_dirty(&self) -> bool {
        !self.modified.is_empty() || !self.untracked.is_empty() || !self.ignored.is_empty()
    }

    /// Moves every ignored entry under `.scratch/` from `ignored` to
    /// `scratch`. For a branch confirmed landed only, which the caller checks:
    /// until then scratch is evidence, and after it everything worth keeping
    /// is in the review cache.
    pub fn drop_scratch(&mut self) {
        let (scratch, rest) = std::mem::take(&mut self.ignored).into_iter().partition(|f| is_scratch(f));
        self.ignored = rest;
        self.scratch.extend(scratch);
    }

    /// The modified, untracked and non-cache ignored entries of `self` that
    /// `earlier` did not have: what appeared between two reads. An ignored
    /// file `earlier` approved to be kept (`kept`) is one it had.
    pub fn since(&self, earlier: &WorktreeFiles) -> WorktreeFiles {
        let new = |now: &[String], then: &[String]| now.iter().filter(|e| !then.contains(e)).cloned().collect();
        WorktreeFiles {
            modified: new(&self.modified, &earlier.modified),
            untracked: new(&self.untracked, &earlier.untracked),
            ignored: new(&self.ignored, &[&earlier.ignored[..], &earlier.kept[..]].concat()),
            ..WorktreeFiles::default()
        }
    }

    /// "1 modified, 2 untracked, 3 ignored, 4 cache".
    pub fn counts(&self) -> String {
        format!(
            "{} modified, {} untracked, {} ignored, {} cache",
            self.modified.len(),
            self.untracked.len(),
            self.ignored.len(),
            self.caches.len()
        )
    }

    /// The standing fix for a regenerable ignored name that stopped the run:
    /// declare it on the repo's `**Discardable**:` line. Empty when nothing
    /// ignored sits outside `.scratch/`, which is evidence and is never
    /// offered for declaring.
    pub fn declare_hint(&self) -> &'static str {
        if self.ignored.iter().any(|n| n.split('/').next() != Some(".scratch")) {
            "; if it is regenerable, a `**Discardable**:` line in the repo's AGENTS.md naming it stops this for good"
        } else {
            ""
        }
    }

    /// "1 modified, 2 untracked file(s) would be lost: f, a, b". Ignored names
    /// lead: `--discard` destroys them unseen, so modified and untracked ones
    /// must never push them out.
    pub fn dirty_text(&self) -> String {
        self.text_with(names_shown(DirtyKind::Ignored, &self.ignored))
    }

    /// `dirty_text` naming every ignored file, for the `--discard` line: it
    /// is the only record of what the removal destroyed.
    pub fn discarded_text(&self) -> String {
        self.text_with(self.ignored.join(", "))
    }

    fn text_with(&self, ignored: String) -> String {
        let kinds: Vec<String> = [("modified", &self.modified), ("untracked", &self.untracked), ("ignored", &self.ignored)]
            .iter()
            .filter(|(_, v)| !v.is_empty())
            .map(|(k, v)| format!("{} {k}", v.len()))
            .collect();
        let others: Vec<String> = self.modified.iter().chain(&self.untracked).cloned().collect();
        let names: Vec<String> = (!self.ignored.is_empty())
            .then_some(ignored)
            .into_iter()
            .chain((!others.is_empty()).then(|| names_shown(DirtyKind::Modified, &others)))
            .collect();
        format!("{} file(s) would be lost: {}", kinds.join(", "), names.join(", "))
    }
}

/// Every file anywhere beneath `dir`, as paths relative to it, or `None` when
/// any part of the walk cannot be read — the caller must not read an
/// unreadable directory as an empty one. A symlink counts as a file and is
/// never descended, so the walk cannot cycle.
fn files_under(dir: &Path, skip: &mut dyn FnMut(&Path) -> bool) -> Option<Vec<String>> {
    let mut out = Vec::new();
    let mut stack = vec![(dir.to_path_buf(), String::new())];
    while let Some((d, prefix)) = stack.pop() {
        for entry in std::fs::read_dir(&d).ok()? {
            let entry = entry.ok()?;
            let rel = format!("{prefix}{}", entry.file_name().to_string_lossy());
            if entry.file_type().ok()?.is_dir() {
                if !skip(&entry.path()) {
                    stack.push((entry.path(), format!("{rel}/")));
                }
            } else {
                out.push(rel);
            }
        }
    }
    out.sort();
    Some(out)
}
