//! One `git status` entry: its path decoded from git's quoting, and whether
//! an ignored one is discardable, as a regenerable cache or a name the repo
//! declares.

use std::path::Path;

/// One `!!` or `??` porcelain entry, decoded once at the boundary in
/// `WorktreeFiles::read`: the path git means, with the trailing `/` git
/// appends to a directory taken off and recorded as `is_dir`. Nothing
/// downstream re-derives either from the shape of a string — a quoted
/// directory ends in `"` on the wire, so a slash test on the raw text
/// misread it as a file.
pub(super) struct IgnoredEntry {
    pub(super) path: String,
    pub(super) is_dir: bool,
}

impl IgnoredEntry {
    /// `raw` is the text after the status code, quoted or not.
    pub(super) fn parse(raw: &str) -> Self {
        let decoded = unquote(raw);
        match decoded.strip_suffix('/') {
            Some(dir) => Self { path: dir.to_string(), is_dir: true },
            None => Self { path: decoded, is_dir: false },
        }
    }

    /// The name as printed: a directory keeps its trailing slash.
    pub(super) fn shown(&self) -> String {
        if self.is_dir { format!("{}/", self.path) } else { self.path.clone() }
    }
}

/// The ignored directory names a removal may discard unasked. Deny by
/// default: an unknown ignored name is kept, because a wrongly kept cache
/// costs a --discard and a wrongly discarded note cannot be undone.
pub const CACHE_DIRS: &[&str] = &["node_modules", "__pycache__", "target", ".venv", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".hypothesis", ".pants.d"];

/// An ignored entry in worktree `wt` is a cache when its own name is in
/// `CACHE_DIRS` (a directory, or a symlink git lists with no trailing
/// slash), or when it sits inside a directory so named that marks itself
/// wholly ignored with a `*` .gitignore — pytest, ruff, mypy and venv write
/// one, so git lists their contents rather than the directory. A file under
/// a directory merely named `target/` is not a cache.
pub(super) fn is_cache(wt: &str, entry: &IgnoredEntry) -> bool {
    let parts: Vec<&str> = entry.path.split('/').collect();
    let last = parts.len() - 1;
    parts.iter().enumerate().any(|(i, name)| {
        CACHE_DIRS.contains(name) && (i == last || ignores_all(&Path::new(wt).join(parts[..=i].join("/"))))
    })
}

/// Git quotes a porcelain path holding a non-ASCII byte, a `"`, a backslash
/// or a control character (`core.quotePath`, on by default): it wraps the
/// path in `"` and C-escapes the inside, so a quoted directory entry ends
/// with `"` rather than `/` and reads as a plain file to anything matching on
/// the slash. Left encoded, an ignored `café/` holding hundreds of files was
/// never walked and still refused as "1 ignored file(s)" — both failures
/// persisting for every name git quotes. Decode once here, at the
/// boundary, so `is_cache`, the walk and every printed name see the path git
/// means rather than its transport encoding. Bytes that are not UTF-8 decode
/// lossily: the replacement character names no file on disk, so the walk
/// cannot open it and the entry stays `ignored` — fail closed, the same
/// answer deny-by-default wants for any directory we cannot read. A string
/// git did not quote is returned untouched.
pub(super) fn unquote(entry: &str) -> String {
    let Some(inner) = entry.strip_prefix('"').and_then(|s| s.strip_suffix('"')) else {
        return entry.to_string();
    };
    let mut out: Vec<u8> = Vec::with_capacity(inner.len());
    let mut bytes = inner.bytes().peekable();
    while let Some(b) = bytes.next() {
        if b != b'\\' {
            out.push(b);
            continue;
        }
        match bytes.next() {
            Some(b'n') => out.push(b'\n'),
            Some(b't') => out.push(b'\t'),
            Some(b'r') => out.push(b'\r'),
            Some(b'b') => out.push(0x08),
            Some(b'f') => out.push(0x0c),
            Some(b'v') => out.push(0x0b),
            Some(b'a') => out.push(0x07),
            // Up to three octal digits: how git writes any byte it has to
            // escape, one escape per byte of a multi-byte character.
            Some(d @ b'0'..=b'7') => {
                let mut v = u32::from(d - b'0');
                for _ in 0..2 {
                    let Some(n @ b'0'..=b'7') = bytes.peek().copied() else { break };
                    bytes.next();
                    v = v * 8 + u32::from(n - b'0');
                }
                out.push(v as u8);
            }
            Some(c) => out.push(c),
            // A trailing backslash is malformed; keep it rather than guess.
            None => out.push(b'\\'),
        }
    }
    String::from_utf8_lossy(&out).into_owned()
}

/// `dir/.gitignore` has a `*` line: the tool that made `dir` ignores it whole.
fn ignores_all(dir: &Path) -> bool {
    std::fs::read_to_string(dir.join(".gitignore")).is_ok_and(|s| s.lines().any(|l| l.trim() == "*"))
}

/// The names the repo declares discardable: the backtick spans on the
/// `**Discardable**:` line of `primary`'s AGENTS.md, a trailing `/`
/// dropped. One path component each, with at most a leading or trailing `*`;
/// `.git`, `.scratch` and a bare `*` are never honoured, since a declaration
/// that reached them would discard the evidence this guard exists to keep.
/// An unreadable file or a missing line declares nothing.
pub(super) fn declared_discardable(primary: &str) -> Vec<String> {
    let Ok(text) = std::fs::read_to_string(Path::new(primary).join("AGENTS.md")) else { return Vec::new() };
    let Some(line) = text.lines().find_map(|l| l.strip_prefix("**Discardable**:")) else { return Vec::new() };
    line.split('`')
        .skip(1)
        .step_by(2)
        .map(|n| n.trim_end_matches('/').to_string())
        .filter(|n| !n.is_empty() && !n.contains('/') && !matches!(n.as_str(), ".git" | ".scratch" | "*" | "." | ".."))
        .collect()
}

/// A path component of `entry` matches a declared name, which covers
/// everything beneath it. Unlike a cache, no `.gitignore` is required: the
/// repo's own word is the approval.
pub(super) fn is_declared(names: &[String], entry: &IgnoredEntry) -> bool {
    // A glob can match a name the parse refused (`.*` matches `.scratch`), so
    // the evidence and git directories are excluded here too, at any depth.
    if entry.path.split('/').any(|c| matches!(c, ".git" | ".scratch")) {
        return false;
    }
    entry.path.split('/').any(|c| {
        names.iter().any(|n| match (n.strip_prefix('*'), n.strip_suffix('*')) {
            (Some(suffix), _) => c.ends_with(suffix),
            (_, Some(prefix)) => c.starts_with(prefix),
            _ => c == n,
        })
    })
}
