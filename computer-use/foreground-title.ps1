# Prints "<process>`t<title>" of the foreground window. foreground-title.sh is
# the caller and does the judging.
#   -List <part>   instead, prints the handles of the Chrome windows whose title
#                  holds <part>, comma-separated.
#   -Raise <part>  first waits for such a window and brings it to the front:
#                  one that is not in -Old (new, or retitled by the launch),
#                  else after 5 s the only one there is. Exit 3 when neither
#                  turns up in 10 s or it does not come to the front.
#   -Window <hwnd> brings that one window (any program's) to the front. Exit 4
#                  when <hwnd> is not an open window, 1 when that same handle
#                  is not the foreground window afterwards (never judged by
#                  title).
param([string]$Raise = '', [string]$List = '', [string]$Old = '', [string]$Window = '')

[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type @"
using System; using System.Text; using System.Runtime.InteropServices; using System.Collections.Generic;
public class Fg {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc p, IntPtr l);
  [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern bool IsWindow(IntPtr h);
  [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] static extern bool BringWindowToTop(IntPtr h);
  [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h, int cmd);
  [DllImport("user32.dll")] static extern bool AttachThreadInput(uint a, uint b, bool attach);
  [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();

  public static string Title(IntPtr h) {
    var sb = new StringBuilder(1024);
    GetWindowText(h, sb, 1024);
    return sb.ToString();
  }

  public static List<IntPtr> Windows() {
    var r = new List<IntPtr>();
    EnumWindows((h, l) => { if (IsWindowVisible(h)) r.Add(h); return true; }, IntPtr.Zero);
    return r;
  }

  // Restore if minimized, then borrow the foreground thread's input queue so
  // SetForegroundWindow is allowed (as flow/bin/herdr-focus-pick.ps1 does).
  public static void Front(IntPtr h) {
    if (IsIconic(h)) ShowWindow(h, 9);
    uint pid;
    uint fg = GetWindowThreadProcessId(GetForegroundWindow(), out pid);
    uint me = GetCurrentThreadId();
    bool attached = fg != me && AttachThreadInput(fg, me, true);
    BringWindowToTop(h);
    SetForegroundWindow(h);
    if (attached) AttachThreadInput(fg, me, false);
  }
}
"@

function Owner($h) {
  $id = [uint32]0
  [Fg]::GetWindowThreadProcessId($h, [ref]$id) | Out-Null
  (Get-Process -Id $id -ErrorAction SilentlyContinue).ProcessName
}

function Matching($part) {
  @([Fg]::Windows() | Where-Object {
    [Fg]::Title($_).IndexOf($part, [StringComparison]::OrdinalIgnoreCase) -ge 0 -and (Owner $_) -eq 'chrome'
  })
}

if ($List) {
  (Matching $List | ForEach-Object { $_.ToInt64() }) -join ','
  exit 0
}

$status = 0
if ($Window) {
  $n = [long]0
  if (-not [long]::TryParse($Window, [ref]$n) -or -not [Fg]::IsWindow([IntPtr]$n)) { exit 4 }
  [Fg]::Front([IntPtr]$n)
  Start-Sleep -Milliseconds 300
  if ([Fg]::GetForegroundWindow() -ne [IntPtr]$n) { $status = 1 }
}
if ($Raise) {
  $before = @($Old -split ',' | Where-Object { $_ })
  $start = Get-Date
  $hit = $null
  do {
    $all = @(Matching $Raise)
    $hit = $all | Where-Object { $before -notcontains [string]$_.ToInt64() } | Select-Object -First 1
    if (-not $hit -and $all.Count -eq 1 -and ((Get-Date) - $start).TotalSeconds -ge 5) { $hit = $all[0] }
    if ($hit) { break }
    Start-Sleep -Milliseconds 300
  } while (((Get-Date) - $start).TotalSeconds -lt 10)
  if ($hit) {
    [Fg]::Front($hit)
    Start-Sleep -Milliseconds 300
  }
  if (-not $hit -or [Fg]::GetForegroundWindow() -ne $hit) { $status = 3 }
}

$h = [Fg]::GetForegroundWindow()
"{0}`t{1}" -f (Owner $h), [Fg]::Title($h)
exit $status
