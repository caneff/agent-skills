//! Shared library for the `/implement` lane's Rust commands: the
//! base-branch resolver, typed `gh` output, worktree reads, code-target classification,
//! atomic file replacement and a command runner. A module lands here when a
//! command uses it, never ahead of one.

pub mod atomic;
pub mod exploration;
pub mod git_origin;
pub mod io_safe;
pub mod issue_state;
pub mod run_file;
pub mod runner;
pub mod targets;
pub mod ticket_body;
pub mod worktree;
pub mod worktree_files;
