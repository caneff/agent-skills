// A subagent's or teammate's Bash call runs in this session, under its id, and
// nothing in the call's environment names the agent. The mod reads the call's
// `agentId` and passes it to each `job-run` the command starts as `--agent
// <id>`, which job-run records in the run's `launcher` file. LAUNCH matches
// `job-run` only where a command starts and only before an option that starts
// a run, so `job-run --name` as text in an argument is left as typed; a
// command holding a heredoc (`<<`) is left whole, since a body line can start
// with `job-run`. A missed launch, or an id that is not a plain word
// (PLAIN_ID), records no launcher, and that run wakes the lead.
// flow/claude/hooks/wrap-background-jobs.sh holds the same rule for the calls
// it wraps.
const LAUNCH =
  /(^|[;&|(\n])([ \t]*(?:(?:[A-Za-z_]\w*=\S*|nohup|env|time|exec|command)[ \t]+)*(?:(?:bash|sh)[ \t]+-c[ \t]+["'])?(?:["']?[\w./~${}-]*\/)?job-run["']?)(?=[ \t]+--(?!(?:status|wait|check|agent|stop)\b)[a-z])/g
const PLAIN_ID = /^[A-Za-z0-9@._-]+$/

// The command as the tool should run it.
export const nameLauncher = (command: string, agentId: string | undefined): string =>
  agentId !== undefined && PLAIN_ID.test(agentId) && !command.includes('<<')
    ? command.replace(LAUNCH, `$1$2 --agent '${agentId}'`)
    : command
