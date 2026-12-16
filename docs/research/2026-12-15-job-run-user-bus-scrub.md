# job-run's user-bus scrub: measurements (#2896)

Measured 2026-12-15 on this box (WSL2, systemd 255.4, D-Bus 1.14.10).

## Which address keeps a client off the user bus

| `DBUS_SESSION_BUS_ADDRESS` | `dbus-send --session` (libdbus, Chromium's client) | `busctl --user` (sd-bus) | `systemd-run --user --scope` | `systemctl --user` |
|---|---|---|---|---|
| unset | reaches the bus | reaches the bus | works | works |
| `disabled:` | fails | fails | works | works |
| `unix:path=/nonexistent` | fails | fails | works | works |

An unset address is not enough, because libdbus and sd-bus both fall back to
`$XDG_RUNTIME_DIR/bus`. `systemd-run --user` and `systemctl --user` reach the
user manager through its private socket (`$XDG_RUNTIME_DIR/systemd/private`),
so a `job-run` inside a job still applies its cap. job-run uses
`unix:path=/nonexistent`, the value the controller measured with Chromium
(`impl1730-seam7`: 6 Chrome processes in its scope, none outside).

These also worked with the bus disabled: `gh` (its token is in `hosts.yml`, not
a keyring), `git ls-remote`, `npm --version`.

## Scale of the escape

Only each Chromium's browser process moved into an
`app-org.chromium.Chromium-*` scope, at about 100 MB each. Its renderers stayed
in the job's scope. The escape did not cause the WSL crashes of 2026-12-15;
see the issue's comment of 18:26Z.

## Live probe: under the fixed job-run with `--memory 1G`

`job-run --name probe-2896 --memory 1G --timeout 300 -- node probe.js`, where
the script launches headless Chromium through Playwright 1.64.1
(`~/src/sudokupad-scripts/node_modules/playwright`), lists the Chrome
processes, and then has a page allocate 40 × 64 MB.

- The job's environment had `DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent`.
- Six `chrome-headless` processes ran, and every one's `/proc/<pid>/cgroup` was
  `0::/user.slice/user-1000.slice/user@1000.service/app.slice/job-run-563580-probe-2896.scope`.
  The probe's sweep also listed six from another job (`impl1730-seam7`),
  which were in that job's own scope.
- `journalctl --user --since <start> | grep -c app-org.chromium` returned `0`.
- The kernel log showed `oom-kill:constraint=CONSTRAINT_MEMCG,...,oom_memcg=.../job-run-563580-probe-2896.scope,task=chrome-headless`
  and `Memory cgroup out of memory: Killed process ... (chrome-headless) ... anon-rss:910352kB`.
- job-run recorded the kill: `finished probe-2896 rc=0 cause=exit ... a process in it went over the 1G memory cap and was killed; the job still exited 0`.
- `free -m` afterwards: 40107 MB total, 36157 MB available. WSL stayed up.
