# WSL loses DNS: Windows runs out of ephemeral ports (2026-11-29)

**Symptom.** Claude Code sessions report `API Error: Can't reach the API server — check your internet or DNS (EAI_AGAIN)`, and `gh` reports `error connecting to api.github.com`. On 2026-11-28 the drain stopped at 23:28Z on the second, and 14 `EAI_AGAIN` errors hit session transcripts in the 23:00Z hour. Transcripts from the last 30 days hold 58 `EAI_AGAIN` lines: 22 dated 2026-11-28, 5 dated 2026-11-29, and 31 with no timestamp.

**Evidence.**

- WSL resolves through the DNS tunnel: `/etc/resolv.conf` is `nameserver 10.255.255.254`, plus a Tailscale search domain. Windows itself uses the Wi-Fi router, 192.168.50.1, and the Tailscale service is running.
- The Windows System log records ephemeral-port exhaustion on most days. Tcpip event 4266 means the UDP ports ran out, and 4231 means the TCP ports ran out. There are 33 such events from 2026-10-30 to 2026-11-28; 24 are UDP and 9 are TCP. The ones nearest the drain failure are TCP at 2026-11-28T22:07Z and UDP at 09:16Z. Windows suppresses repeats of these events, so one logged event can cover a longer outage.
- A DNS lookup needs a free UDP port. A lookup made while the UDP ports are exhausted fails, which is what `EAI_AGAIN` reports.
- The TCP dynamic range has been narrowed to 57200 + 8,336 ports, against the default of 49152 + 16,384. Administered exclusions also reserve blocks of 100 ports inside it, from 62190 upward. The UDP range is at its default of 49152 + 16,384.
- A snapshot on 2026-11-29, with no outage under way, was normal: 301 TCP connections (iCUE held 80 of them, 130 were Bound) and 83 UDP endpoints. Whatever exhausts the ports is a burst, so a single snapshot cannot name it.

**Not established.** No log names the process that exhausts the ports. Plausible candidates, all unconfirmed: a burst of DNS-tunnel lookups from many parallel WSL sessions, or iCUE, Plex or Google Drive on the Windows side. Finding it needs per-process port counts logged during an event.

**Logger running (Chris's go, 2026-11-29).** The scheduled task `PortLog` starts at logon. It runs `C:\Users\canef\portlog\portlog.ps1` hidden, through `conhost --headless`. Once a minute it appends a line to `C:\Users\canef\portlog\portlog.txt` with the TCP and UDP totals and the top five owning processes for each. The first line was written at 2026-11-29T13:45:04Z: tcp=295, udp=85. At the next Tcpip 4231 or 4266 event, read the log lines around that event's time to name the burster. To remove the logger, run `Unregister-ScheduledTask -TaskName PortLog -Confirm:$false`, then stop the `powershell.exe` process running `portlog.ps1`.
