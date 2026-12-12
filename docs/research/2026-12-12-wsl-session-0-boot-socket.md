# What puts WSL's boot socket in Windows session 0 (#1625, from #2201)

Measured 2026-12-12 on the boot of 2026-12-06. Question from #2201: what
starts WSL before sign-in, so that `/run/WSL/2_interop` (and `1_interop`, a
link to it) reaches session 0?

## Findings

- Not before sign-in. Windows booted 14:08:29, the console logon session
  started 14:08:48, and `/init` (pid 2) with its `2_interop` socket came up at
  14:09:00–01, after sign-in.
- Two Task Scheduler tasks fire at logon, and both last ran 14:08:50:
  - `\Start WSL bot`: `wsl.exe -d Ubuntu-24.04 -u caneff --exec /bin/true`,
    LogonType `Interactive`, so it runs in session 1.
  - `\WSL`: `wsl.exe -d Ubuntu-24.04`, LogonType `Password` ("run whether user
    is logged on or not"), so it runs non-interactively in session 0. Its last
    result was `267014` (0x41306, terminated).
- A Startup-folder `wsl-keepalive.vbs` runs
  `wsl.exe -d Ubuntu-24.04 -u caneff --exec /usr/bin/sleep infinity` in session 1.
- Socket sessions at the time of measuring: `1_interop` and `2_interop` reached
  session 0; every other socket under `/run/WSL/` reached session 1.

## Reading

`/init`'s socket serves whichever `wsl.exe` booted the distro. Of the launchers
that fire at logon, only `\WSL` runs in session 0, so it is the likely cause.
This is not proven: both tasks fired in the same second, and which `wsl.exe`
booted the VM was not recorded.

## What would settle it, and the fix it points to

Changing `\WSL` to "run only when user is logged on" (LogonType `Interactive`),
or deleting it since `\Start WSL bot` and the keepalive already start the
distro, and then checking `2_interop`'s session after the next reboot. That is
a Windows configuration change for Chris to make. Until then
`flow/bin/windows-session-exec` passes over the session-0 boot socket for MCP
servers, and the shell repoint never chooses it for a dead `WSL_INTEROP`.

## How it was measured

PowerShell through interop: `Get-ScheduledTask` filtered on actions naming
`wsl`, each task's `Principal.LogonType` and `Get-ScheduledTaskInfo`,
`Win32_OperatingSystem.LastBootUpTime`, `Win32_LogonSession` (types 2 and 11),
and `(Get-Process -Id $PID).SessionId` with `WSL_INTEROP` set to each socket.
`ps -o lstart` gave `/init`'s start.
