//! `resolve-controller <name>`: prints the address `SendMessage` takes for a
//! controller named in a brief. The brief carries the controller's herdr
//! agent name, which survives a restart; the Claude session name, which does
//! not, is resolved here, at send time: herdr agent name -> `agent_session`
//! id -> the live `~/.claude/sessions/*.json` record's current `name`. A name
//! that is no herdr agent is accepted only if exactly one live session bears
//! it now. Nothing resolves, or several sessions bear the name -> exit 1 with
//! the reason, never a guess. A name that resolves is then connected to on the
//! live record's `messagingSocketPath` (nothing sent): a missing path, a
//! refused connection or one not accepted within 3 s is exit 1, naming the
//! path and the error.

use lane::herdr::HERDR_QUERY_TIMEOUT;
use lane::sessions::LiveSession;
use lane::{herdr, runner::quiet_stdout_timeout, sessions};
use std::path::Path;
use std::os::unix::net::UnixStream;
use std::process::ExitCode;
use std::sync::mpsc;
use std::time::Duration;

/// How long a connect may take before the socket counts as unreachable: a
/// full listen backlog blocks `connect` forever otherwise.
const CONNECT_TIMEOUT: Duration = Duration::from_secs(3);

fn fail(msg: &str) -> ExitCode {
    eprintln!("resolve-controller: {msg}");
    ExitCode::from(1)
}

/// Opens a connection to `session`'s `messagingSocketPath` and closes it,
/// sending nothing: the test runs from the sender's side, where a
/// moved socket directory or a stale socket file shows up as an error. `Err`
/// is the sentence naming the path and why it cannot be reached; a record
/// with no socket key names its own file, the only path there is.
fn reachable(home: &Path, session: &LiveSession) -> Result<(), String> {
    let name = &session.name;
    if session.socket.is_empty() {
        let record = home.join(".claude/sessions").join(format!("{}.json", session.pid));
        return Err(format!("{name}'s session record {} has no messagingSocketPath, so nothing can deliver to it", record.display()));
    }
    let path = session.socket.clone();
    let (tx, rx) = mpsc::channel();
    let target = path.clone();
    std::thread::spawn(move || {
        let _ = tx.send(UnixStream::connect(&target).map(drop));
    });
    match rx.recv_timeout(CONNECT_TIMEOUT) {
        Ok(Ok(())) => Ok(()),
        Ok(Err(e)) => Err(format!("{name}'s messaging socket {path} is unreachable: {e}")),
        Err(_) => Err(format!("{name}'s messaging socket {path} did not accept a connection within {}s", CONNECT_TIMEOUT.as_secs())),
    }
}

/// Prints the session's name when its socket is reachable, else exits 1 with why.
fn print_if_reachable(home: &Path, session: &LiveSession) -> ExitCode {
    match reachable(home, session) {
        Ok(()) => {
            println!("{}", session.name);
            ExitCode::SUCCESS
        }
        Err(why) => fail(&why),
    }
}

/// Exit 1 naming every one of `matches`, the live sessions bearing `name`:
/// `SendMessage` takes the name, so it could deliver to any of them (#2919).
fn refuse_shared_name(name: &str, matches: &[LiveSession]) -> ExitCode {
    let listed: Vec<String> = matches.iter().map(|s| format!("pid {} (cwd {})", s.pid, s.cwd)).collect();
    fail(&format!("{} live sessions bear the name {name}: {}; nothing was resolved", matches.len(), listed.join(", ")))
}

/// The worker's recorded controller session, and how `target` named it.
struct Recorded {
    session: LiveSession,
    /// `target` is the herdr agent name the session runs under.
    by_agent: bool,
}

/// The live controller session recorded for the worker running in the
/// current directory, when it is the one `target` names.
fn recorded_controller(home: &Path, target: &str, agents: &[herdr::Agent]) -> Option<Recorded> {
    let cwd = std::env::current_dir().ok()?.display().to_string();
    for (pid, start) in lane::workers::controllers_of_workspace_holding(home, &cwd) {
        let Some(session) = sessions::live_all(home).into_iter().find(|s| s.pid == pid) else { continue };
        if pid.parse::<i32>().ok().and_then(lane::proc_info::read_stat).map(|s| s.start).as_deref() != Some(start.as_str()) {
            continue;
        }
        let by_agent = agents.iter().any(|a| a.given_name() == Some(target) && a.session() == session.session_id);
        if session.name == target || by_agent {
            return Some(Recorded { session, by_agent });
        }
    }
    None
}

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.iter().any(|a| a == "--help" || a == "-h") {
        println!(
            "usage: resolve-controller <name>\n\
             Prints the live Claude session name SendMessage takes for <name>, which is\n\
             either a herdr agent name (herdr agent list -> agent_session.value ->\n\
             ~/.claude/sessions/*.json name) or a session name a live session bears now.\n\
             Exit 1, naming every match (pid, cwd), when several live sessions bear\n\
             that session name.\n\
             Exit 1, naming the path and the error, when that session's messagingSocketPath\n\
             is missing, refuses a connection or does not accept one within 3 s (the\n\
             connection sends nothing)."
        );
        return ExitCode::SUCCESS;
    }
    let [target] = args.as_slice() else { return fail("exactly one argument: a herdr agent name (the controller from the brief, or a worker)") };
    let home = std::env::var("HOME").unwrap_or_default();
    let home = Path::new(&home);

    // A listing that failed is not "herdr has no agents": say so, and never fall
    // through to the session-name branch on an answer herdr never gave.
    let Some(listing) = quiet_stdout_timeout("herdr", &["agent", "list"], HERDR_QUERY_TIMEOUT) else {
        return fail("herdr agent list failed or timed out; nothing was resolved");
    };
    let agents = match herdr::parse_agents(&listing) {
        Some(a) => a,
        None => return fail("herdr agent list gave output of an unexpected shape"),
    };
    // The session id dispatch recorded for this worker's controller comes
    // first (#1980): a controller session and a worker's herdr agent can bear
    // one name, and the herdr-name-first order then printed the worker. It
    // answers only for a name that controller bears (its session name, or the
    // herdr agent name its session runs under), never for any other target.
    if let Some(Recorded { session, by_agent }) = recorded_controller(home, target, &agents) {
        if !by_agent {
            let matches = sessions::live_named(home, target);
            if matches.len() > 1 {
                return refuse_shared_name(target, &matches);
            }
        }
        return print_if_reachable(home, &session);
    }
    if let Some(agent) = agents.iter().find(|a| a.given_name() == Some(target.as_str())) {
        return match sessions::named_session_of(home, agent.session()) {
            Some(session) => print_if_reachable(home, &session),
            None => fail(&format!("herdr agent {target} runs session {:?}, which no live session record names", agent.session())),
        };
    }
    match sessions::live_named(home, target).as_slice() {
        [] => fail(&format!("{target} is neither a herdr agent name nor the name of a live session")),
        [session] => print_if_reachable(home, session),
        matches => refuse_shared_name(target, matches),
    }
}
